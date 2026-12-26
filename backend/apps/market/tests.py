from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import Broker, BrokerServer
from apps.accounts.services import create_demo_account
from apps.gateway.contracts import GatewayCapabilities
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.registry import get_gateway
from apps.market.consumers import (
    MarketStreamAccessError,
    build_market_stream_config,
    parse_market_stream_symbols,
)
from apps.market.models import (
    BrokerSymbolMapping,
    BrokerSymbolRule,
    MarketBar,
    MarketBarCacheState,
    MarketDataFeed,
    TradingInstrument,
)
from apps.market.services import LIVE_BAR_CACHE_TTL, get_market_data_feed
from apps.market.symbols import (
    AmbiguousBrokerSymbolError,
    BrokerSymbolNormalizer,
    resolve_broker_instrument,
)


User = get_user_model()


class MarketStreamSymbolsTests(TestCase):
    def test_legacy_single_symbol_query_is_supported(self):
        self.assertEqual(
            parse_market_stream_symbols({"symbol": ["EURUSDrfd"]}),
            ["EURUSDrfd"],
        )

    def test_multiple_symbols_are_parsed(self):
        self.assertEqual(
            parse_market_stream_symbols(
                {"symbols": ["EURUSDrfd,GBPUSDrfd,XAUUSDrfd"]}
            ),
            ["EURUSDrfd", "GBPUSDrfd", "XAUUSDrfd"],
        )

    def test_empty_duplicate_or_oversized_symbol_lists_are_rejected(self):
        for query in (
            {"symbols": [""]},
            {"symbols": ["EURUSD,,GBPUSD"]},
            {"symbols": ["EURUSD,EURUSD"]},
            {"symbols": [",".join(f"SYM{i}" for i in range(101))]},
            {"symbols": ["X" * 33]},
        ):
            with self.subTest(query=query), self.assertRaises(ValueError):
                parse_market_stream_symbols(query)


class MarketStreamConfigTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="market-stream-user",
            password="test-password",
        )
        self.other_user = User.objects.create_user(
            username="market-stream-other",
            password="test-password",
        )
        self.account, _ = create_demo_account(self.user)

    def test_demo_gateway_does_not_claim_to_provide_live_ticks(self):
        config = build_market_stream_config(
            self.account.pk,
            self.user.pk,
            "EURUSD",
        )

        self.assertIsNone(config)

    def test_user_cannot_subscribe_to_another_users_account(self):
        other_account, _ = create_demo_account(self.other_user)

        with self.assertRaises(MarketStreamAccessError):
            build_market_stream_config(
                other_account.pk,
                self.user.pk,
                "EURUSD",
            )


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
        self.assertTrue(second.data["cached"])

    def test_overlapping_request_fetches_only_uncovered_tail(self):
        first_end = self.start + timedelta(minutes=10)
        self.assertEqual(
            self.get_bars(to=first_end.isoformat()).status_code,
            200,
        )

        gateway = get_gateway(self.account)
        with (
            patch("apps.market.views.get_gateway", return_value=gateway),
            patch.object(gateway, "list_bars", wraps=gateway.list_bars) as list_bars,
        ):
            response = self.get_bars(
                **{
                    "from": (self.start + timedelta(minutes=5)).isoformat(),
                    "to": (self.start + timedelta(minutes=15)).isoformat(),
                }
            )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["cached"])
        self.assertEqual(len(response.data["results"]), 2)
        list_bars.assert_called_once()
        self.assertEqual(
            list_bars.call_args.kwargs["start"],
            self.start + timedelta(minutes=10),
        )
        self.assertEqual(
            list_bars.call_args.kwargs["end"],
            self.start + timedelta(minutes=15),
        )

    def test_internal_cache_gap_is_filled_without_refetching_neighbors(self):
        self.assertEqual(
            self.get_bars(
                to=(self.start + timedelta(minutes=5)).isoformat()
            ).status_code,
            200,
        )
        self.assertEqual(
            self.get_bars(
                **{
                    "from": (self.start + timedelta(minutes=10)).isoformat(),
                    "to": (self.start + timedelta(minutes=15)).isoformat(),
                }
            ).status_code,
            200,
        )

        gateway = get_gateway(self.account)
        with (
            patch("apps.market.views.get_gateway", return_value=gateway),
            patch.object(gateway, "list_bars", wraps=gateway.list_bars) as list_bars,
        ):
            response = self.get_bars(
                to=(self.start + timedelta(minutes=15)).isoformat()
            )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["cached"])
        self.assertEqual(len(response.data["results"]), 3)
        list_bars.assert_called_once()
        self.assertEqual(
            list_bars.call_args.kwargs["start"],
            self.start + timedelta(minutes=5),
        )
        self.assertEqual(
            list_bars.call_args.kwargs["end"],
            self.start + timedelta(minutes=10),
        )
        self.assertEqual(
            MarketBarCacheState.objects.filter(account=self.account).count(),
            3,
        )

    def test_stale_current_candle_refreshes_without_refetching_closed_history(self):
        now = self.start + timedelta(minutes=7)
        with patch("apps.market.views.timezone.now", return_value=now):
            initial = self.get_bars(to=now.isoformat())
        self.assertEqual(initial.status_code, 200)

        state = MarketBarCacheState.objects.get(account=self.account)
        state.refreshed_at = now - timedelta(
            seconds=LIVE_BAR_CACHE_TTL.total_seconds() + 1
        )
        state.save(update_fields=("refreshed_at", "updated_at"))

        gateway = get_gateway(self.account)
        with (
            patch("apps.market.views.timezone.now", return_value=now),
            patch("apps.market.views.get_gateway", return_value=gateway),
            patch.object(gateway, "list_bars", wraps=gateway.list_bars) as list_bars,
        ):
            refreshed = self.get_bars(to=now.isoformat())

        self.assertEqual(refreshed.status_code, 200)
        self.assertFalse(refreshed.data["cached"])
        list_bars.assert_called_once()
        self.assertEqual(
            list_bars.call_args.kwargs["start"],
            self.start + timedelta(minutes=5),
        )
        self.assertEqual(
            list_bars.call_args.kwargs["end"],
            self.start + timedelta(minutes=10),
        )
        self.assertEqual(
            MarketBarCacheState.objects.filter(account=self.account).count(),
            2,
        )

    @patch("apps.market.views.prewarm_market_bars.delay")
    def test_market_request_marks_cache_active_and_schedules_history_prewarm(
        self,
        prewarm,
    ):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.get_bars()

        self.assertEqual(response.status_code, 200)
        prewarm.assert_called_once_with(
            str(self.account.pk),
            str(TradingInstrument.objects.get(
                broker=self.account.broker,
                symbol="EURUSD",
            ).pk),
            "M5",
            self.start.isoformat(),
            100,
        )
        state = MarketBarCacheState.objects.get(account=self.account)
        self.assertIsNotNone(state.last_requested_at)

    def test_market_activity_ping_updates_recently_used_range(self):
        self.get_bars()
        state = MarketBarCacheState.objects.get(account=self.account)
        previous_access = self.start
        state.last_requested_at = previous_access
        state.save(update_fields=("last_requested_at", "updated_at"))

        response = self.client.post(
            "/api/v1/market/bars/activity/",
            {
                "account_id": str(self.account.pk),
                "symbol": "EURUSD",
                "timeframe": "M5",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 202)
        self.assertTrue(response.data["active"])
        state.refresh_from_db()
        self.assertGreater(state.last_requested_at, previous_access)

    def test_user_cannot_mark_another_users_market_range_active(self):
        other_account, _ = create_demo_account(self.other_user)
        response = self.client.post(
            "/api/v1/market/bars/activity/",
            {
                "account_id": str(other_account.pk),
                "symbol": "EURUSD",
                "timeframe": "M5",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 404)

    def test_market_activity_ping_requires_authentication(self):
        self.client.force_authenticate(user=None)
        response = self.client.post(
            "/api/v1/market/bars/activity/",
            {
                "account_id": str(self.account.pk),
                "symbol": "EURUSD",
                "timeframe": "M5",
            },
            format="json",
        )
        self.assertIn(response.status_code, (401, 403))

    def test_moving_end_within_same_candle_reuses_cache(self):
        first = self.get_bars(to=(self.start + timedelta(minutes=12)).isoformat())
        with patch("apps.market.views.get_gateway") as get_gateway:
            second = self.get_bars(
                to=(self.start + timedelta(minutes=13)).isoformat()
            )

        self.assertEqual(first.data["results"], second.data["results"])
        self.assertTrue(second.data["cached"])
        get_gateway.assert_not_called()

    def test_partial_candle_is_preserved_on_cache_hit(self):
        start = self.start + timedelta(minutes=1)
        end = self.start + timedelta(minutes=4)
        params = {"from": start.isoformat(), "to": end.isoformat()}

        first = self.get_bars(**params)
        second = self.get_bars(**params)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data["results"], second.data["results"])
        self.assertTrue(second.data["cached"])
        self.assertEqual(len(second.data["results"]), 1)
        self.assertEqual(
            second.data["results"][0]["time"],
            self.start.isoformat().replace("+00:00", "Z"),
        )

    def test_refreshing_overlapping_range_does_not_refresh_old_coverage(self):
        self.get_bars()
        old_state = MarketBarCacheState.objects.get(
            account=self.account,
            instrument__symbol="EURUSD",
            timeframe="M5",
        )
        expired_at = datetime.now(timezone.utc) - timedelta(days=2)
        old_state.refreshed_at = expired_at
        old_state.save(update_fields=("refreshed_at", "updated_at"))

        shifted_start = self.start + timedelta(minutes=5)
        shifted_end = self.end + timedelta(minutes=5)
        shifted = self.get_bars(
            **{"from": shifted_start.isoformat(), "to": shifted_end.isoformat()}
        )
        self.assertEqual(shifted.status_code, 200)
        self.assertFalse(shifted.data["cached"])
        self.assertEqual(
            MarketBarCacheState.objects.filter(account=self.account).count(),
            2,
        )

        first_candle = self.get_bars(
            **{
                "from": self.start.isoformat(),
                "to": (self.start + timedelta(minutes=5)).isoformat(),
            }
        )
        self.assertEqual(first_candle.status_code, 200)
        self.assertTrue(first_candle.data["cached"])
        old_state.refresh_from_db()
        self.assertEqual(old_state.refreshed_at, expired_at)

    def test_feed_identity_changes_when_server_configuration_changes(self):
        server = BrokerServer.objects.create(
            broker=self.account.broker,
            name="Demo MT5 Server",
            ws_host="mt5-a.example.test",
            tls_server_name="mt5-a.example.test",
            is_demo=True,
        )
        self.account.server = server.name
        self.account.save(update_fields=("server", "updated_at"))

        first = self.get_bars()
        first_feed = MarketDataFeed.objects.get(account=self.account)
        self.assertEqual(first.data["feed"]["server"], server.name)
        self.assertEqual(
            first_feed.server_config["ws_host"],
            "mt5-a.example.test",
        )

        server.ws_host = "mt5-b.example.test"
        server.tls_server_name = "mt5-b.example.test"
        server.save(update_fields=("ws_host", "tls_server_name", "updated_at"))

        second = self.get_bars()
        feeds = MarketDataFeed.objects.filter(account=self.account)

        self.assertFalse(second.data["cached"])
        self.assertEqual(feeds.count(), 2)
        self.assertNotEqual(first.data["feed_id"], second.data["feed_id"])
        self.assertEqual(
            MarketBar.objects.filter(account=self.account)
            .values("feed")
            .distinct()
            .count(),
            2,
        )

    def test_feed_identity_changes_when_environment_changes(self):
        first_feed = get_market_data_feed(self.account)
        self.account.environment = "real"
        self.account.save(update_fields=("environment", "updated_at"))

        second_feed = get_market_data_feed(self.account)

        self.assertNotEqual(first_feed.identity, second_feed.identity)
        self.assertEqual(second_feed.environment, "real")

    def test_bars_are_persisted_and_reused_from_postgresql_cache(self):
        first = self.get_bars()

        self.assertEqual(first.status_code, 200)
        self.assertFalse(first.data["cached"])
        self.assertEqual(
            MarketBar.objects.filter(
                account=self.account,
                instrument__symbol="EURUSD",
                timeframe="M5",
            ).count(),
            3,
        )
        self.assertTrue(
            MarketBar.objects.filter(
                account=self.account,
                instrument__symbol="EURUSD",
                timeframe="M5",
                volume_type=MarketBar.VolumeType.SYNTHETIC,
                synthetic=True,
            ).exists()
        )

        with patch("apps.market.views.get_gateway") as get_gateway:
            second = self.get_bars()

        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.data["cached"])
        get_gateway.assert_not_called()

    def test_historical_cache_does_not_expire(self):
        self.get_bars()
        state = MarketBarCacheState.objects.get(
            account=self.account,
            instrument__symbol="EURUSD",
            timeframe="M5",
        )
        expired_at = datetime.now(timezone.utc) - timedelta(days=2)
        state.refreshed_at = expired_at
        state.save(update_fields=("refreshed_at", "updated_at"))

        with patch("apps.market.views.get_gateway") as get_gateway:
            response = self.get_bars()

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["cached"])
        state.refresh_from_db()
        self.assertEqual(state.refreshed_at, expired_at)
        get_gateway.assert_not_called()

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
        self.assertEqual(
            response.data["detail"],
            "No gateway is registered for adapter 'missing-adapter'.",
        )

    @patch(
        "apps.market.views.get_gateway",
        side_effect=GatewayUnavailable("MT5 adapter is not configured."),
    )
    def test_market_api_returns_underlying_safe_gateway_diagnostic(
        self, get_gateway
    ):
        response = self.get_bars()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["detail"], "MT5 adapter is not configured.")
        get_gateway.assert_called_once()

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

class BrokerSymbolNormalizerTests(TestCase):
    def setUp(self):
        self.broker = Broker.objects.create(
            slug="symbol-test",
            name="Symbol Test Broker",
            adapter_key="mt5",
        )

    def test_alfa_forex_rfd_suffix_rule_is_seeded(self):
        broker = Broker.objects.get(slug="alfa-forex")
        normalizer = BrokerSymbolNormalizer(broker)

        self.assertEqual(normalizer.normalize("EURUSDrfd"), "EURUSD")
        self.assertEqual(normalizer.normalize("GBPUSDrfd"), "GBPUSD")

    def test_rules_strip_broker_prefix_and_suffix(self):
        BrokerSymbolRule.objects.create(
            broker=self.broker,
            suffix="rfd",
            priority=10,
        )
        BrokerSymbolRule.objects.create(
            broker=self.broker,
            prefix="m",
            suffix=".a",
            priority=20,
        )
        normalizer = BrokerSymbolNormalizer(self.broker)

        self.assertEqual(normalizer.normalize("EURUSDrfd"), "EURUSD")
        self.assertEqual(normalizer.normalize("mGBPUSD.a"), "GBPUSD")
        self.assertEqual(normalizer.normalize("USDJPY"), "USDJPY")

    def test_exact_mapping_overrides_prefix_suffix_rules(self):
        BrokerSymbolRule.objects.create(broker=self.broker, suffix=".a")
        BrokerSymbolMapping.objects.create(
            broker=self.broker,
            broker_symbol="GOLD.a",
            canonical_symbol="XAUUSD",
        )
        normalizer = BrokerSymbolNormalizer(self.broker)

        self.assertEqual(normalizer.normalize("GOLD.a"), "XAUUSD")
        self.assertEqual(normalizer.normalize("EURUSD.a"), "EURUSD")

    def test_rules_are_scoped_to_the_selected_broker(self):
        other_broker = Broker.objects.create(
            slug="other-symbol-test",
            name="Other Symbol Broker",
            adapter_key="mt5",
        )
        BrokerSymbolRule.objects.create(
            broker=self.broker,
            prefix="m",
        )

        normalizer = BrokerSymbolNormalizer(other_broker)

        self.assertEqual(normalizer.normalize("mEURUSD"), "mEURUSD")


class BrokerInstrumentResolutionTests(TestCase):
    def setUp(self):
        self.broker = Broker.objects.create(
            slug="resolve-test",
            name="Resolve Test Broker",
            adapter_key="mt5",
        )

    def create_instrument(self, symbol, canonical_symbol):
        return TradingInstrument.objects.create(
            broker=self.broker,
            symbol=symbol,
            canonical_symbol=canonical_symbol,
            display_name=symbol,
        )

    def test_canonical_symbol_resolves_to_broker_specific_symbol(self):
        instrument = self.create_instrument("EURUSDrfd", "EURUSD")

        self.assertEqual(
            resolve_broker_instrument(self.broker, "EURUSD"), instrument
        )
        self.assertEqual(
            resolve_broker_instrument(self.broker, "EURUSDrfd"), instrument
        )

    def test_ambiguous_canonical_symbol_requires_exact_broker_symbol(self):
        self.create_instrument("EURUSD", "EURUSD")
        self.create_instrument("EURUSD.a", "EURUSD")

        with self.assertRaises(AmbiguousBrokerSymbolError):
            resolve_broker_instrument(self.broker, "EURUSD")

        self.assertEqual(
            resolve_broker_instrument(self.broker, "EURUSD.a").symbol,
            "EURUSD.a",
        )
