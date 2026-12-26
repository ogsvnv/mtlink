from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import Mock

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from apps.accounts.credentials import encrypt_password
from apps.accounts.models import (
    AccountConnection,
    AccountCredential,
    Broker,
    BrokerServer,
    TradingAccount,
)
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.mt5 import AdapterRequestError, MT5ConnectionError, MT5Gateway
from apps.market.models import (
    BrokerSymbolRule,
    Quote,
    TradingInstrument,
)
from apps.market.symbols import resolve_broker_instrument
from apps.trading.models import Deal, Position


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
        BrokerServer.objects.update_or_create(
            broker=self.broker,
            name=self.account.server,
            defaults={
                "tls_server_name": "trade.alfaforex.ru",
                "is_demo": True,
            },
        )
        AccountConnection.objects.create(
            account=self.account,
            status=AccountConnection.Status.CONNECTED,
        )
        self.gateway = MT5Gateway()
        self.gateway.client = Mock()
        self.symbol_requests = 0
        self.deal_results = [
            {
                "ticket": 3001,
                "order": 2001,
                "position": 1001,
                "symbol": "EURUSD",
                "side": "buy",
                "entry": "in",
                "volume": 0.1,
                "price": 1.07,
                "profit": 0,
                "commission": -0.1,
                "swap": 0,
                "executed_at": "2026-12-22T10:01:00Z",
            }
        ]
        self.position_results = [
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
            self.symbol_requests += 1
            specification_available = self.symbol_requests > 1
            return {
                "results": [
                    {
                        "name": "EURUSD",
                        "digits": 5,
                        "point": 0.00001 if specification_available else 0,
                        "contract_size": 100000 if specification_available else 0,
                        "specification_available": specification_available,
                        "min_volume_raw": 10000000 if specification_available else 0,
                        "max_volume_raw": 10000000000 if specification_available else 0,
                        "volume_step_raw": 10000000 if specification_available else 0,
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
        if path.endswith("/orders"):
            return {
                "results": [
                    {
                        "ticket": 2001,
                        "symbol": "EURUSD",
                        "type": "buy_limit",
                        "volume": 0.1,
                        "price": 1.07,
                    }
                ]
            }
        if path.endswith("/deals"):
            return {"results": self.deal_results}
        if path.endswith("/positions"):
            return {"results": self.position_results}
        return {}

    def test_gateway_rejects_server_environment_mismatch(self):
        BrokerServer.objects.filter(
            broker=self.broker,
            name=self.account.server,
        ).update(is_demo=False)

        health = self.gateway.test_connection(self.account)

        self.assertFalse(health.available)
        self.assertIn("environment does not match", health.error_message)

    def test_gateway_exposes_mt5_trading_capabilities(self):
        self.assertTrue(self.gateway.capabilities.trading)
        self.assertTrue(self.gateway.capabilities.positions)
        self.assertTrue(self.gateway.capabilities.orders)
        self.assertFalse(self.gateway.capabilities.pending_order_modification)

    def test_mt5_gateway_accepts_real_accounts(self):
        self.account.environment = TradingAccount.Environment.REAL
        self.account.save(update_fields=("environment",))
        self.gateway._validate_account(self.account)

    def test_trade_submission_treats_adapter_transport_failure_as_unknown(self):
        from apps.gateway.exceptions import GatewayExecutionUnknown

        self.gateway.client.post.side_effect = GatewayUnavailable(
            "MT5 adapter request failed."
        )

        with self.assertRaises(GatewayExecutionUnknown):
            self.gateway._submit_trade(
                self.account,
                {
                    "operation": "market_buy",
                    "symbol": "EURUSD",
                    "volume": 0.1,
                    "request_id": "ambiguous-request",
                },
            )

    def test_trade_submission_keeps_session_parameters_in_query(self):
        payload = {
            "operation": "market_buy",
            "symbol": "EURUSD",
            "volume": 0.1,
            "comment": "manual entry",
            "request_id": "test-request",
        }
        self.gateway.client.post.return_value = {
            "status": "filled",
            "order": 10,
            "deal": 11,
            "position": 12,
            "retcode": 10009,
        }

        result = self.gateway._submit_trade(self.account, payload)

        self.gateway.client.post.assert_called_once_with(
            "/v1/sessions/2000095616/trade",
            payload,
            params={"server": "AlfaForex-Demo", "profile_key": "alfa-forex"},
        )
        self.assertEqual(result["status"], "filled")

    def test_connection_check_preserves_initial_adapter_error(self):
        self.gateway.client.get.side_effect = AdapterRequestError(404, "session_not_found")
        self.gateway.client.post.side_effect = AdapterRequestError(
            502, "tls_error", "Ошибка TLS: сертификат сервера не подтверждён."
        )

        health = self.gateway.test_connection(self.account)

        self.assertFalse(health.available)
        self.assertEqual(health.error_code, "tls_error")
        self.assertIn("сертификат", health.error_message)

    def test_connection_check_returns_adapter_diagnostic(self):
        self.gateway.client.get.side_effect = [{
            "state": "reconnecting", "has_error": True,
            "error_code": "tls_error",
            "error_message": "Ошибка TLS: не удалось проверить защищённое соединение с сервером.",
        }]
        health = self.gateway.test_connection(self.account)
        self.assertFalse(health.available)
        self.assertEqual(health.error_code, "tls_error")
        self.assertIn("TLS", health.error_message)

    def test_adapter_http_error_preserves_safe_status_and_code(self):
        self.gateway.client.get.side_effect = AdapterRequestError(
            401,
            "unauthorized",
            "sensitive adapter response must not be forwarded",
        )

        with self.assertRaises(MT5ConnectionError) as context:
            self.gateway._fetch("/v1/sessions/2000095616/positions", {})

        self.assertEqual(context.exception.code, "unauthorized")
        self.assertIn("HTTP 401, unauthorized", str(context.exception))
        self.assertNotIn("sensitive adapter response", str(context.exception))

    def test_connection_check_returns_adapter_http_error_code(self):
        self.gateway.client.get.side_effect = AdapterRequestError(
            401,
            "unauthorized",
            "sensitive adapter response must not be forwarded",
        )

        health = self.gateway.test_connection(self.account)

        self.assertFalse(health.available)
        self.assertEqual(health.error_code, "unauthorized")
        self.assertIn("HTTP 401, unauthorized", health.error_message)
        self.assertNotIn("sensitive adapter response", health.error_message)

    def test_connection_check_persists_account_snapshot(self):
        health = self.gateway.test_connection(self.account)

        self.assertTrue(health.available)
        snapshot = self.account.snapshots.latest("observed_at")
        self.assertEqual(snapshot.balance, Decimal("1000.25"))
        self.assertIsNone(snapshot.free_margin)
        self.assertEqual(snapshot.currency, "USD")
        self.account.refresh_from_db()
        self.assertEqual(self.account.leverage, 100)

    def test_connection_check_rejects_empty_account_payload(self):
        self.gateway.client.get.side_effect = [
            {"state": "connected"},
            {"login": 2000095616, "balance": 0, "equity": 0, "currency": ""},
        ]

        health = self.gateway.test_connection(self.account)

        self.assertFalse(health.available)
        self.assertEqual(health.error_code, "broker_data_unavailable")
        self.assertIn("не вернул корректные данные", health.error_message)
        self.assertEqual(self.account.snapshots.count(), 0)

    def test_connection_check_rejects_account_identity_mismatch(self):
        self.gateway.client.get.side_effect = [
            {"state": "connected"},
            {"login": 12345678, "balance": 1000, "equity": 1000, "currency": "USD"},
        ]

        health = self.gateway.test_connection(self.account)

        self.assertFalse(health.available)
        self.assertEqual(health.error_code, "broker_data_unavailable")
        self.assertEqual(self.account.snapshots.count(), 0)

    def test_missing_credentials_returns_unavailable_health(self):
        self.account.credentials.delete()
        self.account = TradingAccount.objects.get(pk=self.account.pk)

        health = self.gateway.test_connection(self.account)

        self.assertFalse(health.available)
        self.assertEqual(health.error_code, "connection_failed")

    def test_unknown_symbol_specification_is_not_stored_as_zero(self):
        instruments = self.gateway.list_instruments(self.account)

        self.assertEqual(len(instruments), 1)
        self.assertIsNone(instruments[0].point)
        self.assertIsNone(instruments[0].contract_size)
        self.assertIsNone(instruments[0].min_volume)
        self.assertIsNone(instruments[0].max_volume)
        self.assertIsNone(instruments[0].volume_step)

    def test_quote_subscription_refreshes_symbol_specification(self):
        self.gateway.list_quotes(self.account)

        instrument = TradingInstrument.objects.get(
            broker=self.broker,
            symbol="EURUSD",
        )
        self.assertEqual(instrument.point, Decimal("0.00001"))
        self.assertEqual(instrument.contract_size, Decimal("100000"))
        self.assertEqual(instrument.min_volume, Decimal("0.1"))
        self.assertEqual(instrument.max_volume, Decimal("100"))
        self.assertEqual(instrument.volume_step, Decimal("0.1"))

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

    def test_quote_sync_keeps_available_quotes_when_some_symbols_have_no_tick(self):
        symbol = {
            "name": "EURUSDrfd",
            "digits": 5,
            "specification_available": False,
        }
        second_symbol = {
            "name": "AAPL",
            "digits": 2,
            "specification_available": False,
        }
        third_symbol = {
            "name": "GBPUSDrfd",
            "digits": 5,
            "specification_available": False,
        }
        self.gateway.client.get.side_effect = [
            {"state": "connected"},
            {"results": [symbol, second_symbol, third_symbol]},
            {"state": "connected"},
            {
                "results": [
                    {
                        "symbol": "EURUSDrfd",
                        "bid": 1.08,
                        "ask": 1.0802,
                        "time": "2026-12-23T00:00:00Z",
                    },
                    {
                        "symbol": "AAPL",
                        "bid": 0,
                        "ask": 0,
                        "time": "2026-12-23T00:00:00Z",
                    },
                ]
            },
            {"state": "connected"},
            {"results": [symbol, second_symbol, third_symbol]},
        ]

        quotes = self.gateway.list_quotes(self.account)

        self.assertEqual(len(quotes), 1)
        self.assertEqual(quotes[0].instrument.symbol, "EURUSDrfd")
        self.assertFalse(Quote.objects.filter(
            account=self.account, instrument__symbol__in=("AAPL", "GBPUSDrfd")
        ).exists())

    def test_order_sync_is_idempotent_and_keeps_unknown_timestamp_null(self):
        first = self.gateway.list_orders(self.account)
        second = self.gateway.list_orders(self.account)

        self.assertEqual(len(first), 1)
        self.assertEqual(first[0].pk, second[0].pk)
        self.assertEqual(first[0].external_id, "2001")
        self.assertEqual(first[0].side, "buy")
        self.assertIsNone(first[0].created_at_broker)

    def test_deal_sync_is_idempotent(self):
        first = self.gateway.list_deals(self.account)
        second = self.gateway.list_deals(self.account)

        self.assertEqual(len(first), 1)
        self.assertEqual(first[0].pk, second[0].pk)
        self.assertEqual(first[0].external_id, "3001")
        self.assertEqual(first[0].entry_type, "in")
        self.assertEqual(first[0].commission, Decimal("-0.1"))

    def test_deal_sync_skips_balance_operations_and_maps_partial_close_entries(self):
        self.gateway.client.get.side_effect = [
            {"state": "connected"},
            {
                "results": [
                    {
                        "ticket": 3000,
                        "symbol": "",
                        "side": "buy",
                        "entry": "entry_2",
                        "volume": 0,
                        "profit": 100000,
                    },
                    {
                        "ticket": 3001,
                        "order": 2001,
                        "position": 1001,
                        "symbol": "EURUSD",
                        "side": "buy",
                        "entry": "entry_2",
                        "volume": 0.1,
                        "price": 1.07,
                        "profit": 0,
                        "commission": -0.1,
                        "swap": 0,
                        "executed_at": "2026-12-22T10:01:00Z",
                    },
                ]
            },
            {"state": "connected"},
            {"results": [{"name": "EURUSD", "digits": 5}]},
        ]

        deals = self.gateway.list_deals(self.account)

        self.assertEqual(len(deals), 1)
        self.assertEqual(deals[0].external_id, "3001")
        self.assertEqual(deals[0].entry_type, "inout")
        self.assertFalse(
            self.account.deals.filter(external_id="3000").exists()
        )

    def test_position_sync_logs_received_and_synchronized_counts(self):
        with self.assertLogs("apps.gateway.mt5", level="INFO") as logs:
            positions = self.gateway.list_positions(self.account)

        self.assertTrue(positions)
        self.assertTrue(any("MT5 positions received:" in line for line in logs.output))
        self.assertTrue(any("MT5 positions synchronized:" in line for line in logs.output))

    def test_position_sync_creates_instrument_when_symbol_catalog_is_empty(self):
        def adapter_response_without_symbols(path, params=None):
            if path.endswith("/symbols"):
                return {"results": []}
            return self.adapter_response(path, params)

        self.gateway.client.get.side_effect = adapter_response_without_symbols

        positions = self.gateway.list_positions(self.account)

        self.assertEqual(len(positions), 1)
        self.assertEqual(positions[0].instrument.symbol, "EURUSD")
        self.assertEqual(positions[0].status, Position.Status.OPEN)
        self.assertTrue(
            TradingInstrument.objects.filter(
                broker=self.broker,
                symbol="EURUSD",
                display_name="EURUSD",
            ).exists()
        )

    def test_missing_position_symbol_does_not_create_canonical_alias_collision(self):
        BrokerSymbolRule.objects.update_or_create(
            broker=self.broker,
            prefix="",
            suffix="rfd",
            defaults={"priority": 100, "is_active": True},
        )
        self.position_results = [
            {**self.position_results[0], "symbol": "EURUSDrfd"}
        ]

        positions = self.gateway.list_positions(self.account)

        catalog_instrument = TradingInstrument.objects.get(
            broker=self.broker,
            symbol="EURUSD",
        )
        fallback_instrument = positions[0].instrument
        self.assertEqual(fallback_instrument.symbol, "EURUSDrfd")
        self.assertEqual(fallback_instrument.canonical_symbol, "")
        self.assertEqual(
            resolve_broker_instrument(self.broker, "EURUSD"),
            catalog_instrument,
        )
        self.assertEqual(
            resolve_broker_instrument(self.broker, "EURUSDrfd"),
            fallback_instrument,
        )
        self.assertEqual(
            TradingInstrument.objects.filter(
                broker=self.broker,
                canonical_symbol="EURUSD",
                is_active=True,
            ).count(),
            1,
        )

    def test_order_sync_creates_instrument_when_symbol_catalog_is_empty(self):
        def adapter_response_without_symbols(path, params=None):
            if path.endswith("/symbols"):
                return {"results": []}
            return self.adapter_response(path, params)

        self.gateway.client.get.side_effect = adapter_response_without_symbols

        orders = self.gateway.list_orders(self.account)

        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0].instrument.symbol, "EURUSD")
        self.assertTrue(
            TradingInstrument.objects.filter(
                broker=self.broker,
                symbol="EURUSD",
            ).exists()
        )

    def test_deal_sync_creates_instrument_when_symbol_catalog_is_empty(self):
        def adapter_response_without_symbols(path, params=None):
            if path.endswith("/symbols"):
                return {"results": []}
            return self.adapter_response(path, params)

        self.gateway.client.get.side_effect = adapter_response_without_symbols

        deals = self.gateway.list_deals(self.account)

        self.assertEqual(len(deals), 1)
        self.assertEqual(deals[0].instrument.symbol, "EURUSD")
        self.assertTrue(
            TradingInstrument.objects.filter(
                broker=self.broker,
                symbol="EURUSD",
            ).exists()
        )

    def test_position_sync_keeps_missing_position_unconfirmed_without_exit_deal(self):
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

        self.assertEqual(len(first), 2)
        self.assertEqual([item.pk for item in first], [item.pk for item in second])
        self.assertEqual(
            Position.objects.filter(
                account=self.account,
                status=Position.Status.OPEN,
            ).count(),
            1,
        )
        stale.refresh_from_db()
        self.assertEqual(stale.status, Position.Status.UNKNOWN)
        self.assertIn(stale.pk, {item.pk for item in first})

    def test_position_sync_closes_missing_position_only_after_full_exit_history(self):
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
            side=Position.Side.BUY,
            volume=Decimal("0.10"),
            open_price=Decimal("1.08"),
            opened_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        )
        self.deal_results = [
            {
                "ticket": 4001, "order": 2001, "position": 1000,
                "symbol": "EURUSD", "side": "buy", "entry": "in",
                "volume": 0.1, "price": 1.08, "profit": 0,
                "commission": 0, "swap": 0,
                "executed_at": "2026-12-21T10:00:00Z",
            },
            {
                "ticket": 4002, "order": 2002, "position": 1000,
                "symbol": "EURUSD", "side": "sell", "entry": "out",
                "volume": 0.1, "price": 1.09, "profit": 1,
                "commission": 0, "swap": 0,
                "executed_at": "2026-12-21T11:00:00Z",
            },
        ]

        positions = self.gateway.list_positions(self.account)

        stale.refresh_from_db()
        self.assertEqual(stale.status, Position.Status.CLOSED)
        self.assertNotIn(stale.pk, {item.pk for item in positions})

    def test_position_sync_keeps_partially_exited_missing_position_unconfirmed(self):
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
            side=Position.Side.BUY,
            volume=Decimal("0.10"),
            open_price=Decimal("1.08"),
            opened_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        )
        self.deal_results = [
            {
                "ticket": 4001, "order": 2001, "position": 1000,
                "symbol": "EURUSD", "side": "buy", "entry": "in",
                "volume": 0.1, "price": 1.08, "profit": 0,
                "commission": 0, "swap": 0,
                "executed_at": "2026-12-21T10:00:00Z",
            },
            {
                "ticket": 4002, "order": 2002, "position": 1000,
                "symbol": "EURUSD", "side": "sell", "entry": "out",
                "volume": 0.05, "price": 1.09, "profit": 0.5,
                "commission": 0, "swap": 0,
                "executed_at": "2026-12-21T11:00:00Z",
            },
        ]

        positions = self.gateway.list_positions(self.account)

        stale.refresh_from_db()
        self.assertEqual(stale.status, Position.Status.UNKNOWN)
        self.assertIn(stale.pk, {item.pk for item in positions})

    def test_close_position_requires_matching_exit_deal_and_position_snapshot(self):
        from apps.gateway.exceptions import GatewayExecutionUnknown

        instrument = TradingInstrument.objects.create(
            broker=self.broker,
            symbol="EURUSD",
            display_name="EURUSD",
            point=Decimal("0.00001"),
            contract_size=Decimal("100000"),
        )
        position = Position.objects.create(
            account=self.account,
            instrument=instrument,
            external_id="1001",
            side=Position.Side.BUY,
            volume=Decimal("0.10"),
            open_price=Decimal("1.07"),
            opened_at=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
        )
        self.position_results = []
        self.gateway.client.post.return_value = {
            "status": "filled",
            "order": 0,
            "deal": 5002,
            "position": 1001,
            "volume": 0.1,
            "retcode": 10009,
        }

        with self.assertRaises(GatewayExecutionUnknown):
            self.gateway.close_position(
                self.account,
                position,
                Decimal("0.10"),
            )

        position.refresh_from_db()
        self.assertEqual(position.status, Position.Status.UNKNOWN)

    def test_close_position_is_confirmed_by_exit_deal_and_absent_position(self):
        instrument = TradingInstrument.objects.create(
            broker=self.broker,
            symbol="EURUSD",
            display_name="EURUSD",
            point=Decimal("0.00001"),
            contract_size=Decimal("100000"),
        )
        position = Position.objects.create(
            account=self.account,
            instrument=instrument,
            external_id="1001",
            side=Position.Side.BUY,
            volume=Decimal("0.10"),
            open_price=Decimal("1.07"),
            opened_at=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
        )
        self.position_results = []
        self.deal_results = [
            {
                "ticket": 5001, "order": 2001, "position": 1001,
                "symbol": "EURUSD", "side": "buy", "entry": "in",
                "volume": 0.1, "price": 1.07, "profit": 0,
                "commission": 0, "swap": 0,
                "executed_at": "2026-12-22T10:00:00Z",
            },
            {
                "ticket": 5002, "order": 2002, "position": 1001,
                "symbol": "EURUSD", "side": "sell", "entry": "out",
                "volume": 0.1, "price": 1.08, "profit": 1,
                "commission": 0, "swap": 0,
                "executed_at": "2026-12-22T11:00:00Z",
            },
        ]
        self.gateway.client.post.return_value = {
            "status": "filled",
            "order": 0,
            "deal": 5002,
            "position": 1001,
            "volume": 0.1,
            "retcode": 10009,
        }

        result = self.gateway.close_position(
            self.account,
            position,
            Decimal("0.10"),
        )

        position.refresh_from_db()
        self.assertEqual(result.status, "filled")
        self.assertEqual(position.status, Position.Status.CLOSED)

    def test_partial_close_requires_matching_exit_deal_and_remaining_position_volume(self):
        instrument = TradingInstrument.objects.create(
            broker=self.broker,
            symbol="EURUSD",
            display_name="EURUSD",
            point=Decimal("0.00001"),
            contract_size=Decimal("100000"),
        )
        position = Position.objects.create(
            account=self.account,
            instrument=instrument,
            external_id="1001",
            side=Position.Side.BUY,
            volume=Decimal("0.10"),
            open_price=Decimal("1.07"),
            opened_at=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
        )
        self.position_results = [
            {
                "ticket": 1001, "symbol": "EURUSD", "side": "buy",
                "volume": 0.05, "open_price": 1.07,
                "stop_loss": 0, "take_profit": 1.09,
                "profit": 0.5, "swap": 0, "commission": -0.05,
                "opened_at": "2026-12-22T10:00:00Z",
            }
        ]
        self.deal_results = [
            {
                "ticket": 5001, "order": 2001, "position": 1001,
                "symbol": "EURUSD", "side": "buy", "entry": "in",
                "volume": 0.1, "price": 1.07, "profit": 0,
                "commission": 0, "swap": 0,
                "executed_at": "2026-12-22T10:00:00Z",
            },
            {
                "ticket": 5002, "order": 2002, "position": 1001,
                "symbol": "EURUSD", "side": "sell", "entry": "out",
                "volume": 0.05, "price": 1.08, "profit": 0.5,
                "commission": 0, "swap": 0,
                "executed_at": "2026-12-22T11:00:00Z",
            },
        ]
        self.gateway.client.post.return_value = {
            "status": "partially_filled",
            "order": 0,
            "deal": 5002,
            "position": 1001,
            "volume": 0.05,
            "retcode": 10010,
        }

        result = self.gateway.close_position(
            self.account,
            position,
            Decimal("0.10"),
        )

        position.refresh_from_db()
        self.assertEqual(result.status, "partially_filled")
        self.assertEqual(position.status, Position.Status.OPEN)
        self.assertEqual(position.volume, Decimal("0.05000000"))

    def test_real_mt5_account_can_read_quotes(self):
        self.account.environment = TradingAccount.Environment.REAL
        self.account.save(update_fields=("environment",))
        BrokerServer.objects.filter(
            broker=self.broker,
            name=self.account.server,
        ).update(is_demo=False)

        quotes = self.gateway.list_quotes(self.account)

        self.assertEqual(len(quotes), 1)
        self.assertEqual(quotes[0].instrument.symbol, "EURUSD")

    def test_first_access_opens_session_with_stored_credentials(self):
        account = TradingAccount.objects.create(
            user=self.user,
            broker=self.broker,
            name="New Alfa demo",
            environment=TradingAccount.Environment.DEMO,
            external_id="2000095617",
            server="AlfaForex-Demo-2",
        )
        AccountCredential.objects.create(
            account=account,
            password_encrypted=encrypt_password("new-secret"),
        )
        BrokerServer.objects.create(
            broker=self.broker,
            name=account.server,
            tls_server_name="trade.alfaforex.ru",
            is_demo=True,
        )
        self.gateway.client.get.side_effect = AdapterRequestError(
            404,
            "session_not_found",
        )
        self.gateway.client.post.return_value = {"state": "connected"}

        self.gateway._ensure_session(account)

        self.assertEqual(
            account.connection.status,
            AccountConnection.Status.CONNECTED,
        )
        self.gateway.client.post.assert_called_once_with(
            "/v1/sessions",
            {
                "login": 2000095617,
                "account_id": str(account.pk),
                "password": "new-secret",
                "server": "AlfaForex-Demo-2",
                "profile_key": "alfa-forex",
                "ws_host": "",
                "tls_server_name": "trade.alfaforex.ru",
                "server_time_offset_seconds": 0,
            },
        )

    def test_first_access_uses_server_specific_connection_settings(self):
        account = TradingAccount.objects.create(
            user=self.user,
            broker=self.broker,
            name="Alfa profiled demo",
            environment=TradingAccount.Environment.DEMO,
            external_id="2000095618",
            server="AlfaForexRU-Real",
        )
        AccountCredential.objects.create(
            account=account,
            password_encrypted=encrypt_password("profile-secret"),
        )
        BrokerServer.objects.update_or_create(
            broker=self.broker,
            name=account.server,
            defaults={
                "ws_host": "trade.alfaforex.ru",
                "tls_server_name": "trade.alfaforex.ru",
                "server_time_offset_seconds": 10800,
                "is_demo": True,
            },
        )
        self.gateway.client.get.side_effect = AdapterRequestError(
            404, "session_not_found"
        )
        self.gateway.client.post.return_value = {"state": "connected"}

        self.gateway._ensure_session(account)

        payload = self.gateway.client.post.call_args.args[1]
        self.assertEqual(payload["profile_key"], "alfa-forex")
        self.assertEqual(payload["ws_host"], "trade.alfaforex.ru")
        self.assertEqual(payload["tls_server_name"], "trade.alfaforex.ru")
        self.assertEqual(payload["server_time_offset_seconds"], 10800)

    def test_disabled_server_profile_prevents_session_reuse(self):
        BrokerServer.objects.filter(
            broker=self.broker,
            name=self.account.server,
        ).update(is_active=False)

        with self.assertRaises(GatewayUnavailable):
            self.gateway._ensure_session(self.account)

        self.gateway.client.get.assert_not_called()

    def test_session_requires_explicit_tls_server_name(self):
        BrokerServer.objects.filter(
            broker=self.broker,
            name=self.account.server,
        ).update(tls_server_name="")

        with self.assertRaises(MT5ConnectionError) as context:
            self.gateway._ensure_session(self.account)

        self.assertEqual(context.exception.code, "mt5_tls_profile_required")
        self.gateway.client.get.assert_not_called()

    def test_unverified_account_cannot_reuse_an_existing_session(self):
        other_user = User.objects.create_user(
            username="other-mt5-user",
            password="test-password",
        )
        account = TradingAccount.objects.create(
            user=other_user,
            broker=self.broker,
            name="Unverified Alfa demo",
            environment=TradingAccount.Environment.DEMO,
            external_id=self.account.external_id,
            server=self.account.server,
        )
        AccountCredential.objects.create(
            account=account,
            password_encrypted=encrypt_password("wrong-secret"),
        )

        with self.assertRaises(GatewayUnavailable):
            self.gateway._ensure_session(account)

        self.gateway.client.get.assert_called_once()
        self.gateway.client.post.assert_not_called()

    def test_session_conflict_does_not_claim_an_existing_worker(self):
        account = TradingAccount.objects.create(
            user=self.user,
            broker=self.broker,
            name="Conflicting Alfa demo",
            environment=TradingAccount.Environment.DEMO,
            external_id="2000095618",
            server="AlfaForex-Demo-3",
        )
        AccountCredential.objects.create(
            account=account,
            password_encrypted=encrypt_password("another-secret"),
        )
        BrokerServer.objects.create(
            broker=self.broker,
            name=account.server,
            tls_server_name="trade.alfaforex.ru",
            is_demo=True,
        )
        self.gateway.client.get.side_effect = AdapterRequestError(
            404,
            "session_not_found",
        )
        self.gateway.client.post.side_effect = AdapterRequestError(
            409,
            "session_exists",
        )

        with self.assertRaises(GatewayUnavailable):
            self.gateway._ensure_session(account)

        self.gateway.client.post.assert_called_once()

    def test_candle_symbol_is_encoded_as_path_segment(self):
        from datetime import timedelta

        now = datetime.now(timezone.utc)
        instrument = Mock(symbol="#ABBV")
        self.gateway.client.get.side_effect = [
            {"state": "connected"},
            {"results": []},
        ]

        self.gateway.list_bars(
            self.account, instrument, "M1", now - timedelta(minutes=5), now, 10
        )

        path, params = self.gateway.client.get.call_args.args[0], (
            self.gateway.client.get.call_args.kwargs["params"]
        )
        self.assertEqual(path, "/v1/sessions/2000095616/candles/%23ABBV")
        self.assertEqual(params["timeframe"], "M1")
