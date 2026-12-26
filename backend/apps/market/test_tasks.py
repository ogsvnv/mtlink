from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.accounts.models import AccountTerminalPreference
from apps.accounts.services import create_demo_account
from apps.market.models import (
    MarketBar,
    MarketBarCacheState,
    TradingInstrument,
)
from apps.market.services import get_market_data_feed
from apps.market.tasks import (
    prewarm_account_market_data,
    prewarm_market_bars,
    refresh_active_market_bars,
)


User = get_user_model()


class MarketDataTasksTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="market-tasks-user",
            password="test-password",
        )
        self.account, _ = create_demo_account(self.user)
        self.instrument = TradingInstrument.objects.get(
            broker=self.account.broker,
            symbol="EURUSD",
        )
        self.feed = get_market_data_feed(self.account)

    def test_selected_chart_prewarm_only_downloads_missing_history(self):
        end = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)

        first = prewarm_market_bars.run(
            str(self.account.pk),
            str(self.instrument.pk),
            "M5",
            end.isoformat(),
            2,
        )
        second = prewarm_market_bars.run(
            str(self.account.pk),
            str(self.instrument.pk),
            "M5",
            end.isoformat(),
            2,
        )

        self.assertEqual(first, {"saved": 2, "status": "ok"})
        self.assertEqual(second, {"saved": 0, "status": "ok"})
        self.assertEqual(
            MarketBar.objects.filter(
                account=self.account,
                instrument=self.instrument,
                timeframe="M5",
            ).count(),
            2,
        )

    def test_account_prewarm_respects_saved_watchlist_and_instrument_limit(self):
        AccountTerminalPreference.objects.create(
            account=self.account,
            active_symbols=["GBPUSD"],
        )

        result = prewarm_account_market_data.run(str(self.account.pk))

        self.assertEqual(result, {"prewarmed": 1, "status": "ok"})
        self.assertEqual(
            list(
                MarketBar.objects.filter(account=self.account)
                .order_by()
                .values_list("instrument__symbol", flat=True)
                .distinct()
            ),
            ["GBPUSD"],
        )

    def test_account_prewarm_uses_bounded_default_watchlist(self):
        result = prewarm_account_market_data.run(str(self.account.pk))

        self.assertEqual(result, {"prewarmed": 3, "status": "ok"})
        self.assertLessEqual(
            MarketBar.objects.filter(account=self.account)
            .order_by()
            .values("instrument_id")
            .distinct()
            .count(),
            3,
        )

    def test_periodic_refresh_updates_only_current_bar_for_active_series(self):
        now = datetime(2026, 12, 1, 11, 2, tzinfo=timezone.utc)
        current_start = datetime(2026, 12, 1, 11, 0, tzinfo=timezone.utc)
        old_start = current_start - timedelta(minutes=5)
        MarketBarCacheState.objects.create(
            account=self.account,
            instrument=self.instrument,
            feed=self.feed,
            timeframe="M5",
            coverage_start=old_start,
            coverage_end=current_start,
            refreshed_at=now - timedelta(hours=1),
            last_requested_at=now - timedelta(minutes=1),
            source="demo-gateway",
            synthetic=True,
        )

        with patch("apps.market.tasks.timezone.now", return_value=now):
            result = refresh_active_market_bars.run()

        self.assertEqual(result["refreshed"], 1)
        current_bar = MarketBar.objects.get(
            account=self.account,
            instrument=self.instrument,
            feed=self.feed,
            timeframe="M5",
            time=current_start,
        )
        self.assertFalse(current_bar.is_complete)
        self.assertEqual(
            MarketBarCacheState.objects.filter(
                account=self.account,
                instrument=self.instrument,
                feed=self.feed,
                timeframe="M5",
                coverage_start=current_start,
                coverage_end=current_start + timedelta(minutes=5),
            ).count(),
            1,
        )

    def test_periodic_refresh_ignores_inactive_series(self):
        now = datetime(2026, 12, 1, 11, 2, tzinfo=timezone.utc)
        old_start = datetime(2026, 12, 1, 10, 55, tzinfo=timezone.utc)
        MarketBarCacheState.objects.create(
            account=self.account,
            instrument=self.instrument,
            feed=self.feed,
            timeframe="M5",
            coverage_start=old_start,
            coverage_end=old_start + timedelta(minutes=5),
            refreshed_at=now - timedelta(hours=1),
            last_requested_at=now - timedelta(minutes=11),
            source="demo-gateway",
            synthetic=True,
        )

        with patch("apps.market.tasks.timezone.now", return_value=now):
            result = refresh_active_market_bars.run()

        self.assertEqual(result["refreshed"], 0)
        self.assertFalse(
            MarketBar.objects.filter(
                account=self.account,
                instrument=self.instrument,
                timeframe="M5",
                time=datetime(2026, 12, 1, 11, 0, tzinfo=timezone.utc),
            ).exists()
        )
