from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import TradingAccount
from apps.accounts.services import create_demo_account
from apps.gateway.registry import get_gateway
from apps.market.models import Quote, TradingInstrument
from apps.trading.models import (
    AccountRiskState,
    AuditEvent,
    Deal,
    Order,
    Position,
    RiskProfile,
    TradeRequest,
)


User = get_user_model()


class TradeRequestApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="trader",
            password="test-password",
        )
        self.other_user = User.objects.create_user(
            username="other-trader",
            password="test-password",
        )
        self.account, _ = create_demo_account(self.user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.url = f"/api/v1/accounts/{self.account.pk}/trade-requests/"

    def submit(self, payload=None, key="trade-test-001"):
        return self.client.post(
            self.url,
            payload or {
                "operation": "market_buy",
                "symbol": "EURUSD",
                "volume": "0.10",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def test_pending_order_can_return_placed_without_being_filled(self):
        from apps.gateway.contracts import GatewayExecutionResult

        instrument = TradingInstrument.objects.get(
            broker=self.account.broker,
            symbol="EURUSD",
        )
        gateway = get_gateway(self.account)

        def place_pending_order(**kwargs):
            order = Order.objects.create(
                account=self.account,
                instrument=kwargs["instrument"],
                external_id="mt5-ticket-90001",
                side=kwargs["side"],
                order_type=kwargs["order_type"],
                status=Order.Status.PENDING,
                volume=kwargs["volume"],
                price=kwargs["price"],
                stop_loss=kwargs["stop_loss"],
                take_profit=kwargs["take_profit"],
            )
            return GatewayExecutionResult(
                status="placed",
                external_id=order.external_id,
                details={"order_id": str(order.pk)},
            )

        gateway.place_pending_order = place_pending_order
        with patch("apps.trading.services.get_gateway", return_value=gateway):
            response = self.submit(
                {
                    "operation": "place_pending_order",
                    "symbol": "EURUSD",
                    "side": "buy",
                    "order_type": "limit",
                    "volume": "0.10",
                    "price": "1.08000",
                },
                key="pending-order-placed",
            )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], TradeRequest.Status.PLACED)
        request = TradeRequest.objects.get(pk=response.data["id"])
        self.assertEqual(request.order.external_id, "mt5-ticket-90001")
        self.assertEqual(request.order.status, Order.Status.PENDING)

    def test_market_order_comment_is_stored_and_passed_to_gateway(self):
        gateway = get_gateway(self.account)
        with (
            patch("apps.trading.services.get_gateway", return_value=gateway),
            patch.object(
                gateway,
                "execute_market_order",
                wraps=gateway.execute_market_order,
            ) as execute_market_order,
        ):
            response = self.submit(
                {
                    "operation": "market_buy",
                    "symbol": "EURUSD",
                    "volume": "0.10",
                    "comment": "manual entry",
                },
                key="manual-order-comment",
            )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["comment"], "manual entry")
        self.assertEqual(
            execute_market_order.call_args.kwargs["comment"],
            "manual entry",
        )

    def test_comment_participates_in_idempotency_hash(self):
        first = self.submit(
            {
                "operation": "market_buy",
                "symbol": "EURUSD",
                "volume": "0.10",
                "comment": "first",
            },
            key="comment-idempotency",
        )
        second = self.submit(
            {
                "operation": "market_buy",
                "symbol": "EURUSD",
                "volume": "0.10",
                "comment": "second",
            },
            key="comment-idempotency",
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 409)

    def test_market_buy_creates_position_deal_and_audit_events(self):
        response = self.submit()

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], TradeRequest.Status.FILLED)
        self.assertEqual(response.data["risk_code"], "approved")
        self.assertEqual(Position.objects.filter(account=self.account).count(), 3)
        self.assertEqual(Deal.objects.filter(account=self.account).count(), 3)
        self.assertTrue(
            AuditEvent.objects.filter(
                trade_request_id=response.data["id"],
                event_type="trade_executed",
            ).exists()
        )
        snapshot = self.account.snapshots.first()
        self.assertGreater(snapshot.margin, Decimal("135.00"))
        self.assertLess(snapshot.free_margin, Decimal("9872.67"))

    def test_market_sell_uses_bid_price(self):
        response = self.submit(
            {
                "operation": "market_sell",
                "symbol": "EURUSD",
                "volume": "0.10",
            }
        )

        self.assertEqual(response.status_code, 201)
        position = Position.objects.get(external_id=response.data["external_id"])
        self.assertEqual(position.side, Position.Side.SELL)
        self.assertEqual(position.open_price, Decimal("1.0842100000"))

    def test_idempotent_replay_does_not_execute_twice(self):
        first = self.submit()
        second = self.submit()

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(
            TradeRequest.objects.filter(user=self.user).count(),
            1,
        )
        self.assertEqual(Position.objects.filter(account=self.account).count(), 3)
        self.assertEqual(Deal.objects.filter(account=self.account).count(), 3)

    def test_reusing_key_with_different_payload_returns_conflict(self):
        self.submit()
        response = self.submit(
            {
                "operation": "market_buy",
                "symbol": "EURUSD",
                "volume": "0.20",
            }
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(Position.objects.filter(account=self.account).count(), 3)

    def test_idempotency_key_is_required(self):
        response = self.client.post(
            self.url,
            {
                "operation": "market_buy",
                "symbol": "EURUSD",
                "volume": "0.10",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_volume_step_is_enforced(self):
        response = self.submit(
            {
                "operation": "market_buy",
                "symbol": "EURUSD",
                "volume": "0.015",
            }
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], TradeRequest.Status.RISK_REJECTED)
        self.assertEqual(response.data["risk_code"], "invalid_volume_step")
        self.assertEqual(Position.objects.filter(account=self.account).count(), 2)

    def test_max_order_volume_is_enforced(self):
        RiskProfile.objects.filter(account=self.account).update(
            max_order_volume=Decimal("0.05")
        )

        response = self.submit()

        self.assertEqual(response.data["risk_code"], "max_order_volume_exceeded")
        self.assertEqual(Position.objects.filter(account=self.account).count(), 2)

    def test_max_open_positions_is_enforced(self):
        RiskProfile.objects.filter(account=self.account).update(
            max_open_positions=2
        )

        response = self.submit()

        self.assertEqual(
            response.data["risk_code"],
            "max_open_positions_exceeded",
        )
        self.assertEqual(Position.objects.filter(account=self.account).count(), 2)

    def test_allowed_symbols_are_enforced(self):
        RiskProfile.objects.filter(account=self.account).update(
            allowed_symbols=["GBPUSD"]
        )

        response = self.submit()

        self.assertEqual(response.data["risk_code"], "instrument_not_allowed")

    def test_spread_limit_is_enforced(self):
        RiskProfile.objects.filter(account=self.account).update(
            max_spread_points=10
        )

        response = self.submit()

        self.assertEqual(response.data["risk_code"], "max_spread_exceeded")

    def test_stale_quotes_are_rejected(self):
        RiskProfile.objects.filter(account=self.account).update(
            max_quote_age_seconds=0
        )

        response = self.submit()

        self.assertEqual(response.data["risk_code"], "quote_stale")

    def test_invalid_stop_loss_is_rejected(self):
        response = self.submit(
            {
                "operation": "market_buy",
                "symbol": "EURUSD",
                "volume": "0.10",
                "stop_loss": "1.09000",
            }
        )

        self.assertEqual(response.data["risk_code"], "invalid_stop_loss")

    def test_insufficient_free_margin_is_rejected(self):
        snapshot = self.account.snapshots.first()
        snapshot.free_margin = Decimal("0.01")
        snapshot.save(update_fields=("free_margin",))

        response = self.submit()

        self.assertEqual(
            response.data["risk_code"],
            "insufficient_free_margin",
        )

    def test_real_environment_is_always_rejected(self):
        self.account.environment = TradingAccount.Environment.REAL
        self.account.save(update_fields=("environment",))

        response = self.submit()

        self.assertEqual(response.data["status"], TradeRequest.Status.RISK_REJECTED)
        self.assertEqual(
            response.data["risk_code"],
            "real_account_gateway_unsupported",
        )
        self.assertEqual(Position.objects.filter(account=self.account).count(), 2)

    def test_unknown_trade_result_halts_new_entries_until_reconciled(self):
        from apps.gateway.exceptions import GatewayExecutionUnknown

        gateway = get_gateway(self.account)
        gateway.execute_market_order = lambda **kwargs: (_ for _ in ()).throw(
            GatewayExecutionUnknown("Broker response timed out.")
        )
        with patch("apps.trading.services.get_gateway", return_value=gateway):
            response = self.submit(key="unknown-live-result")

        self.assertEqual(response.data["status"], TradeRequest.Status.UNKNOWN)
        self.assertEqual(response.data["risk_code"], "execution_outcome_unknown")
        profile = RiskProfile.objects.get(account=self.account)
        self.assertTrue(profile.is_halted)
        self.assertIn("unconfirmed", profile.halt_reason)

    def test_unknown_gateway_is_rejected_without_execution(self):
        self.account.broker.adapter_key = "missing-adapter"
        self.account.broker.save(update_fields=("adapter_key",))

        response = self.submit()

        self.assertEqual(response.data["risk_code"], "gateway_unavailable")
        self.assertEqual(Position.objects.filter(account=self.account).count(), 2)

    def test_halt_blocks_new_entries_but_allows_close(self):
        halt = self.client.post(
            f"/api/v1/accounts/{self.account.pk}/risk/halt/",
            {"reason": "Emergency stop"},
            format="json",
        )
        self.assertEqual(halt.status_code, 200)
        self.assertTrue(halt.data["is_halted"])

        rejected = self.submit(key="halted-entry")
        self.assertEqual(rejected.data["risk_code"], "trading_halted")

        position = Position.objects.get(
            account=self.account,
            external_id="DEMO-POS-1001",
        )
        close = self.submit(
            {
                "operation": "close_position",
                "position_id": str(position.pk),
            },
            key="halted-close",
        )
        self.assertEqual(close.data["status"], TradeRequest.Status.FILLED)
        position.refresh_from_db()
        self.assertEqual(position.status, Position.Status.CLOSED)

        resumed = self.client.post(
            f"/api/v1/accounts/{self.account.pk}/risk/resume/",
            {},
            format="json",
        )
        self.assertEqual(resumed.status_code, 200)
        self.assertFalse(resumed.data["is_halted"])

    def test_partial_position_close_reduces_remaining_volume(self):
        position = Position.objects.get(
            account=self.account,
            external_id="DEMO-POS-1001",
        )
        response = self.submit(
            {
                "operation": "close_position",
                "position_id": str(position.pk),
                "volume": "0.05",
            }
        )

        self.assertEqual(
            response.data["status"],
            TradeRequest.Status.PARTIALLY_FILLED,
        )
        position.refresh_from_db()
        self.assertEqual(position.status, Position.Status.OPEN)
        self.assertEqual(position.volume, Decimal("0.05000000"))

    def test_full_position_close_creates_exit_deal_and_updates_balance(self):
        position = Position.objects.get(
            account=self.account,
            external_id="DEMO-POS-1001",
        )
        snapshot = self.account.snapshots.first()
        original_balance = snapshot.balance

        response = self.submit(
            {
                "operation": "close_position",
                "position_id": str(position.pk),
            }
        )

        self.assertEqual(response.data["status"], TradeRequest.Status.FILLED)
        position.refresh_from_db()
        snapshot.refresh_from_db()
        exit_deal = Deal.objects.get(pk=response.data["execution_details"]["deal_id"])
        self.assertEqual(position.status, Position.Status.CLOSED)
        self.assertEqual(exit_deal.entry_type, Deal.EntryType.OUT)
        self.assertEqual(
            snapshot.balance,
            original_balance
            + exit_deal.profit
            + exit_deal.commission
            + exit_deal.swap,
        )
        remaining_unrealized = sum(
            (
                item.profit + item.commission + item.swap
                for item in Position.objects.filter(
                    account=self.account,
                    status=Position.Status.OPEN,
                )
            ),
            Decimal("0"),
        )
        self.assertEqual(snapshot.balance + remaining_unrealized, snapshot.equity)
        self.assertGreater(snapshot.margin, Decimal("0"))
        self.assertLess(snapshot.margin, Decimal("135.00"))

    def test_refreshing_demo_account_does_not_reset_trades(self):
        response = self.submit()
        self.assertEqual(response.data["status"], TradeRequest.Status.FILLED)
        snapshot = self.account.snapshots.first()
        snapshot.refresh_from_db()
        original_margin = snapshot.margin

        refreshed, created = create_demo_account(self.user)

        self.assertFalse(created)
        self.assertEqual(refreshed.pk, self.account.pk)
        self.assertEqual(
            Position.objects.filter(
                account=self.account,
                status=Position.Status.OPEN,
            ).count(),
            3,
        )
        snapshot.refresh_from_db()
        self.assertEqual(snapshot.margin, original_margin)

    def test_user_cannot_trade_or_read_requests_for_another_account(self):
        other_account, _ = create_demo_account(self.other_user)

        response = self.client.post(
            f"/api/v1/accounts/{other_account.pk}/trade-requests/",
            {
                "operation": "market_buy",
                "symbol": "EURUSD",
                "volume": "0.10",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="foreign-account",
        )

        self.assertEqual(response.status_code, 404)

    def test_user_cannot_read_another_users_trade_request(self):
        other_account, _ = create_demo_account(self.other_user)
        other_position = Position.objects.filter(
            account=other_account,
            status=Position.Status.OPEN,
        ).first()
        self.client.force_authenticate(self.other_user)
        other_client = self.client
        response = other_client.post(
            f"/api/v1/accounts/{other_account.pk}/trade-requests/",
            {
                "operation": "close_position",
                "position_id": str(other_position.pk),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="other-user-request",
        )
        request_id = response.data["id"]

        self.client.force_authenticate(self.user)
        detail = self.client.get(f"/api/v1/trade-requests/{request_id}/")

        self.assertEqual(detail.status_code, 404)

    def test_risk_profile_is_read_only_for_account_owner(self):
        response = self.client.get(f"/api/v1/accounts/{self.account.pk}/risk/")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["trading_enabled"])
        self.assertFalse(response.data["is_halted"])

    def test_unknown_position_cannot_be_closed(self):
        response = self.submit(
            {
                "operation": "close_position",
                "position_id": "00000000-0000-0000-0000-000000000001",
            }
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Position not found", response.data["detail"])

    def test_close_remains_available_when_profile_trading_is_disabled(self):
        RiskProfile.objects.filter(account=self.account).update(
            trading_enabled=False
        )
        position = Position.objects.get(
            account=self.account,
            external_id="DEMO-POS-1001",
        )

        response = self.submit(
            {
                "operation": "close_position",
                "position_id": str(position.pk),
            }
        )

        self.assertEqual(response.data["status"], TradeRequest.Status.FILLED)

    def test_close_replay_does_not_create_another_exit_deal(self):
        position = Position.objects.get(
            account=self.account,
            external_id="DEMO-POS-1001",
        )
        payload = {
            "operation": "close_position",
            "position_id": str(position.pk),
        }

        first = self.submit(payload, key="same-close")
        second = self.submit(payload, key="same-close")

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(Deal.objects.filter(account=self.account).count(), 3)

    def test_close_request_rejects_protective_prices(self):
        position = Position.objects.get(
            account=self.account,
            external_id="DEMO-POS-1001",
        )

        response = self.submit(
            {
                "operation": "close_position",
                "position_id": str(position.pk),
                "take_profit": "1.09000",
            }
        )

        self.assertEqual(response.status_code, 400)

    def test_partial_close_moves_only_realized_pnl_to_equity(self):
        position = Position.objects.get(
            account=self.account,
            external_id="DEMO-POS-1001",
        )
        snapshot = self.account.snapshots.first()
        original_equity = snapshot.equity
        original_profit = position.profit

        response = self.submit(
            {
                "operation": "close_position",
                "position_id": str(position.pk),
                "volume": "0.05",
            }
        )

        self.assertEqual(
            response.data["status"],
            TradeRequest.Status.PARTIALLY_FILLED,
        )
        snapshot.refresh_from_db()
        position.refresh_from_db()
        realized_profit = Decimal(response.data["execution_details"]["profit"])
        released_unrealized = Decimal(
            response.data["execution_details"]["released_unrealized_net"]
        )
        self.assertEqual(
            released_unrealized,
            (
                original_profit
                + Decimal("-0.10")
                + Decimal("-0.35")
            ) / 2,
        )
        self.assertEqual(
            snapshot.equity,
            original_equity + realized_profit - Decimal("0.225") - released_unrealized,
        )
        self.assertEqual(position.profit, original_profit / 2)
        self.assertEqual(position.swap, Decimal("-0.05000000"))
        self.assertEqual(position.commission, Decimal("-0.17500000"))

    def test_close_volume_cannot_exceed_open_position(self):
        position = Position.objects.get(
            account=self.account,
            external_id="DEMO-POS-1001",
        )

        response = self.submit(
            {
                "operation": "close_position",
                "position_id": str(position.pk),
                "volume": "0.20",
            }
        )

        self.assertEqual(
            response.data["risk_code"],
            "close_volume_exceeded",
        )
        self.assertEqual(position.volume, Decimal("0.10000000"))


    def test_idempotency_normalizes_equivalent_decimal_formats(self):
        first = self.submit(
            {
                "operation": "market_buy",
                "symbol": "EURUSD",
                "volume": "0.10",
            },
            key="normalized-volume",
        )
        second = self.submit(
            {
                "operation": "market_buy",
                "symbol": "EURUSD",
                "volume": "0.100",
            },
            key="normalized-volume",
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(Position.objects.filter(account=self.account).count(), 3)

    def test_daily_loss_limit_halts_new_entries_at_exact_threshold(self):
        RiskProfile.objects.filter(account=self.account).update(
            max_daily_loss=Decimal("10.00")
        )
        first = self.submit(key="daily-loss-baseline")
        self.assertEqual(first.data["status"], TradeRequest.Status.FILLED)

        snapshot = self.account.snapshots.first()
        baseline = snapshot.equity
        snapshot.equity = baseline - Decimal("10.00")
        snapshot.save(update_fields=("equity",))

        before_positions = Position.objects.filter(account=self.account).count()
        response = self.submit(key="daily-loss-breach")

        self.assertEqual(
            response.data["risk_code"],
            "daily_loss_limit_exceeded",
        )
        self.assertEqual(
            Position.objects.filter(account=self.account).count(),
            before_positions,
        )
        profile = RiskProfile.objects.get(account=self.account)
        self.assertTrue(profile.is_halted)
        self.assertIn("Daily loss", profile.halt_reason)
        event = AuditEvent.objects.get(
            trade_request_id=response.data["id"],
            event_type="risk_limit_halt",
        )
        self.assertEqual(event.details["daily_loss"], "10.00000000")
        self.assertEqual(event.details["breaches"], ["daily_loss"])

    def test_drawdown_is_measured_from_persisted_high_water_mark(self):
        RiskProfile.objects.filter(account=self.account).update(
            max_drawdown_percent=Decimal("10.0000")
        )
        first = self.submit(key="drawdown-baseline")
        self.assertEqual(first.data["status"], TradeRequest.Status.FILLED)

        snapshot = self.account.snapshots.first()
        state = AccountRiskState.objects.get(account=self.account)
        first_peak = snapshot.equity
        self.assertEqual(state.equity_peak, first_peak)

        snapshot.equity = first_peak + Decimal("1000")
        snapshot.save(update_fields=("equity",))
        second = self.submit(key="drawdown-new-peak")
        self.assertEqual(second.data["status"], TradeRequest.Status.FILLED)

        state.refresh_from_db()
        self.assertEqual(state.equity_peak, first_peak + Decimal("1000"))
        snapshot.equity = state.equity_peak * Decimal("0.90")
        snapshot.save(update_fields=("equity",))

        response = self.submit(key="drawdown-breach")

        self.assertEqual(response.data["risk_code"], "max_drawdown_exceeded")
        self.assertEqual(
            Decimal(response.data["risk_details"]["drawdown_percent"]),
            Decimal("10"),
        )
        state.refresh_from_db()
        self.assertEqual(state.equity_peak, first_peak + Decimal("1000"))

    def test_daily_baseline_rolls_over_in_utc_and_preserves_equity_peak(self):
        RiskProfile.objects.filter(account=self.account).update(
            max_daily_loss=Decimal("250.00"),
        )
        snapshot = self.account.snapshots.first()
        day_one = datetime.now(dt_timezone.utc).replace(
            hour=23, minute=59, second=0, microsecond=0
        )
        day_two = day_one + timedelta(minutes=2)
        Quote.objects.filter(account=self.account).update(
            observed_at=day_one
        )

        with patch("apps.trading.risk.timezone.now", return_value=day_one):
            first = self.submit(key="utc-day-one")
        self.assertEqual(first.data["status"], TradeRequest.Status.FILLED, first.data)

        snapshot.refresh_from_db()
        snapshot.equity += Decimal("1000")
        snapshot.save(update_fields=("equity",))
        with patch("apps.trading.risk.timezone.now", return_value=day_one):
            second = self.submit(key="utc-day-one-peak")
        self.assertEqual(second.data["status"], TradeRequest.Status.FILLED)

        snapshot.refresh_from_db()
        snapshot.equity -= Decimal("500")
        snapshot.save(update_fields=("equity",))
        with patch("apps.trading.risk.timezone.now", return_value=day_two):
            third = self.submit(key="utc-day-two")
        self.assertEqual(third.data["status"], TradeRequest.Status.FILLED)

        state = AccountRiskState.objects.get(account=self.account)
        self.assertEqual(state.trading_date, day_two.date())
        self.assertEqual(state.day_start_equity, snapshot.equity)
        self.assertEqual(state.equity_peak, snapshot.equity + Decimal("500"))

        snapshot.equity -= Decimal("250")
        snapshot.save(update_fields=("equity",))
        with patch("apps.trading.risk.timezone.now", return_value=day_two):
            breach = self.submit(key="utc-day-two-limit")
        self.assertEqual(
            breach.data["risk_code"],
            "daily_loss_limit_exceeded",
        )

    def test_loss_limits_fail_closed_without_account_snapshot(self):
        RiskProfile.objects.filter(account=self.account).update(
            max_daily_loss=Decimal("100")
        )
        self.account.snapshots.all().delete()

        response = self.submit(key="missing-risk-snapshot")

        self.assertEqual(
            response.data["risk_code"],
            "account_snapshot_unavailable",
        )
        self.assertFalse(
            AccountRiskState.objects.filter(account=self.account).exists()
        )
        self.assertEqual(
            Position.objects.filter(account=self.account).count(),
            2,
        )

    def test_required_stop_loss_is_enforced(self):
        RiskProfile.objects.filter(account=self.account).update(
            require_stop_loss=True
        )

        missing = self.submit(key="required-stop-missing")
        self.assertEqual(missing.data["risk_code"], "stop_loss_required")

        valid = self.submit(
            {
                "operation": "market_buy",
                "symbol": "EURUSD",
                "volume": "0.10",
                "stop_loss": "1.08000",
            },
            key="required-stop-present",
        )
        self.assertEqual(valid.data["status"], TradeRequest.Status.FILLED)

    def test_required_take_profit_is_enforced(self):
        RiskProfile.objects.filter(account=self.account).update(
            require_take_profit=True
        )

        missing = self.submit(key="required-target-missing")
        self.assertEqual(missing.data["risk_code"], "take_profit_required")

        valid = self.submit(
            {
                "operation": "market_buy",
                "symbol": "EURUSD",
                "volume": "0.10",
                "take_profit": "1.09000",
            },
            key="required-target-present",
        )
        self.assertEqual(valid.data["status"], TradeRequest.Status.FILLED)

    def test_close_remains_available_during_automatic_loss_halt(self):
        RiskProfile.objects.filter(account=self.account).update(
            max_daily_loss=Decimal("1.00")
        )
        baseline_trade = self.submit(key="auto-halt-baseline")
        self.assertEqual(
            baseline_trade.data["status"],
            TradeRequest.Status.FILLED,
        )
        RiskProfile.objects.filter(account=self.account).update(
            require_stop_loss=True,
            require_take_profit=True,
        )

        snapshot = self.account.snapshots.first()
        snapshot.equity -= Decimal("1.00")
        snapshot.save(update_fields=("equity",))
        blocked = self.submit(key="auto-halt-trigger")
        self.assertEqual(
            blocked.data["risk_code"],
            "daily_loss_limit_exceeded",
        )

        position = Position.objects.get(
            account=self.account,
            external_id="DEMO-POS-1001",
        )
        closed = self.submit(
            {
                "operation": "close_position",
                "position_id": str(position.pk),
            },
            key="auto-halt-close",
        )
        self.assertEqual(closed.data["status"], TradeRequest.Status.FILLED)

    def test_resume_does_not_bypass_a_still_breached_loss_limit(self):
        RiskProfile.objects.filter(account=self.account).update(
            max_daily_loss=Decimal("1.00")
        )
        first = self.submit(key="resume-breach-baseline")
        self.assertEqual(first.data["status"], TradeRequest.Status.FILLED)

        snapshot = self.account.snapshots.first()
        snapshot.equity -= Decimal("1.00")
        snapshot.save(update_fields=("equity",))
        blocked = self.submit(key="resume-breach-trigger")
        self.assertEqual(
            blocked.data["risk_code"],
            "daily_loss_limit_exceeded",
        )

        resumed = self.client.post(
            f"/api/v1/accounts/{self.account.pk}/risk/resume/",
            {},
            format="json",
        )
        self.assertEqual(resumed.status_code, 200)
        self.assertFalse(resumed.data["is_halted"])

        before_positions = Position.objects.filter(account=self.account).count()
        blocked_again = self.submit(key="resume-breach-retry")
        self.assertEqual(
            blocked_again.data["risk_code"],
            "daily_loss_limit_exceeded",
        )
        self.assertEqual(
            Position.objects.filter(account=self.account).count(),
            before_positions,
        )
        self.assertTrue(
            RiskProfile.objects.get(account=self.account).is_halted
        )

    def test_risk_profile_api_exposes_new_settings(self):
        RiskProfile.objects.filter(account=self.account).update(
            max_daily_loss=Decimal("125.50"),
            max_drawdown_percent=Decimal("12.5000"),
            require_stop_loss=True,
            require_take_profit=False,
        )

        response = self.client.get(
            f"/api/v1/accounts/{self.account.pk}/risk/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["max_daily_loss"], "125.50000000")
        self.assertEqual(response.data["max_drawdown_percent"], "12.5000")
        self.assertTrue(response.data["require_stop_loss"])
        self.assertFalse(response.data["require_take_profit"])


    def test_pending_limit_order_is_created_through_risk_manager(self):
        response = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "limit",
                "volume": "0.10",
                "price": "1.08000",
                "stop_loss": "1.07000",
                "take_profit": "1.09000",
            },
            key="pending-limit-create",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], TradeRequest.Status.FILLED)
        order = Order.objects.get(pk=response.data["order"])
        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(order.order_type, Order.OrderType.LIMIT)
        self.assertEqual(order.price, Decimal("1.08000"))
        self.assertTrue(
            AuditEvent.objects.filter(
                trade_request_id=response.data["id"],
                event_type="trade_executed",
            ).exists()
        )

    def test_pending_stop_order_sell_uses_below_bid_price(self):
        response = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "sell",
                "order_type": "stop",
                "volume": "0.10",
                "price": "1.08000",
            },
            key="pending-sell-stop",
        )

        self.assertEqual(response.data["status"], TradeRequest.Status.FILLED)
        order = Order.objects.get(pk=response.data["order"])
        self.assertEqual(order.side, Order.Side.SELL)
        self.assertEqual(order.status, Order.Status.PENDING)

    def test_pending_limit_order_with_wrong_side_of_market_is_rejected(self):
        existing_orders = Order.objects.filter(account=self.account).count()
        response = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "limit",
                "volume": "0.10",
                "price": "1.09000",
            },
            key="pending-invalid-limit",
        )

        self.assertEqual(
            response.data["risk_code"],
            "invalid_pending_order_price",
        )
        self.assertEqual(
            Order.objects.filter(account=self.account).count(),
            existing_orders,
        )

    def test_stop_limit_order_type_is_explicitly_unsupported(self):
        existing_orders = Order.objects.filter(account=self.account).count()
        response = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "stop_limit",
                "volume": "0.10",
                "price": "1.09000",
            },
            key="pending-stop-limit",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            Order.objects.filter(account=self.account).count(),
            existing_orders,
        )

    def test_pending_order_rejects_invalid_instrument_specification(self):
        instrument = TradingInstrument.objects.get(
            broker=self.account.broker,
            symbol="EURUSD",
        )
        for field in ("point", "contract_size"):
            with self.subTest(field=field):
                original_value = getattr(instrument, field)
                setattr(instrument, field, Decimal("0"))
                instrument.save(update_fields=(field,))

                response = self.submit(
                    {
                        "operation": "place_pending_order",
                        "symbol": "EURUSD",
                        "side": "buy",
                        "order_type": "limit",
                        "volume": "0.10",
                        "price": "1.08000",
                    },
                    key=f"pending-invalid-spec-{field}",
                )

                self.assertEqual(
                    response.data["risk_code"],
                    "invalid_instrument_specification",
                )
                setattr(instrument, field, original_value)
                instrument.save(update_fields=(field,))

    def test_pending_order_volume_limit_is_enforced(self):
        existing_orders = Order.objects.filter(account=self.account).count()
        RiskProfile.objects.filter(account=self.account).update(
            max_order_volume=Decimal("0.05")
        )
        response = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "limit",
                "volume": "0.10",
                "price": "1.08000",
            },
            key="pending-volume-limit",
        )

        self.assertEqual(
            response.data["risk_code"],
            "max_order_volume_exceeded",
        )
        self.assertEqual(
            Order.objects.filter(account=self.account).count(),
            existing_orders,
        )

    def test_pending_order_respects_daily_loss_limit(self):
        existing_orders = Order.objects.filter(account=self.account).count()
        RiskProfile.objects.filter(account=self.account).update(
            max_daily_loss=Decimal("10.00")
        )
        first = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "limit",
                "volume": "0.10",
                "price": "1.08000",
            },
            key="pending-loss-baseline",
        )
        self.assertEqual(first.data["status"], TradeRequest.Status.FILLED)
        self.assertEqual(
            Order.objects.filter(account=self.account).count(),
            existing_orders + 1,
        )

        snapshot = self.account.snapshots.first()
        snapshot.equity -= Decimal("10.00")
        snapshot.save(update_fields=("equity",))
        response = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "limit",
                "volume": "0.10",
                "price": "1.08000",
            },
            key="pending-daily-loss",
        )

        self.assertEqual(
            response.data["risk_code"],
            "daily_loss_limit_exceeded",
        )
        self.assertTrue(RiskProfile.objects.get(account=self.account).is_halted)
        self.assertEqual(
            Order.objects.filter(account=self.account).count(),
            existing_orders + 1,
        )

    def test_pending_order_requires_protective_levels(self):
        existing_orders = Order.objects.filter(account=self.account).count()
        RiskProfile.objects.filter(account=self.account).update(
            require_stop_loss=True,
            require_take_profit=True,
        )
        response = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "limit",
                "volume": "0.10",
                "price": "1.08000",
                "stop_loss": "1.07000",
            },
            key="pending-required-protection",
        )

        self.assertEqual(response.data["risk_code"], "take_profit_required")
        self.assertEqual(
            Order.objects.filter(account=self.account).count(),
            existing_orders,
        )

    def test_pending_order_can_be_modified(self):
        created = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "limit",
                "volume": "0.10",
                "price": "1.08000",
            },
            key="pending-modify-create",
        )
        order_id = created.data["order"]

        modified = self.submit(
            {
                "operation": "modify_pending_order",
                "order_id": order_id,
                "volume": "0.20",
                "price": "1.08100",
                "stop_loss": "1.07000",
                "take_profit": "1.09000",
            },
            key="pending-modify",
        )

        self.assertEqual(modified.data["status"], TradeRequest.Status.FILLED)
        order = Order.objects.get(pk=order_id)
        self.assertEqual(order.volume, Decimal("0.20"))
        self.assertEqual(order.price, Decimal("1.08100"))
        self.assertEqual(order.stop_loss, Decimal("1.07000"))
        self.assertEqual(order.take_profit, Decimal("1.09000"))

    def test_pending_order_modification_can_clear_protective_prices(self):
        created = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "limit",
                "volume": "0.10",
                "price": "1.08000",
                "stop_loss": "1.07000",
            },
            key="pending-clear-create",
        )
        order_id = created.data["order"]

        modified = self.submit(
            {
                "operation": "modify_pending_order",
                "order_id": order_id,
                "stop_loss": None,
            },
            key="pending-clear-stop",
        )

        self.assertEqual(modified.data["status"], TradeRequest.Status.FILLED)
        self.assertIsNone(Order.objects.get(pk=order_id).stop_loss)

    def test_pending_order_cancel_is_available_during_halt(self):
        created = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "limit",
                "volume": "0.10",
                "price": "1.08000",
            },
            key="pending-cancel-create",
        )
        order_id = created.data["order"]
        self.client.post(
            f"/api/v1/accounts/{self.account.pk}/risk/halt/",
            {"reason": "Emergency stop"},
            format="json",
        )

        cancelled = self.submit(
            {
                "operation": "cancel_pending_order",
                "order_id": order_id,
            },
            key="pending-cancel",
        )

        self.assertEqual(cancelled.data["status"], TradeRequest.Status.FILLED)
        self.assertEqual(
            Order.objects.get(pk=order_id).status,
            Order.Status.CANCELLED,
        )

    def test_pending_order_modification_is_blocked_during_halt(self):
        created = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "limit",
                "volume": "0.10",
                "price": "1.08000",
            },
            key="pending-halt-modify-create",
        )
        order_id = created.data["order"]
        self.client.post(
            f"/api/v1/accounts/{self.account.pk}/risk/halt/",
            {"reason": "Emergency stop"},
            format="json",
        )

        response = self.submit(
            {
                "operation": "modify_pending_order",
                "order_id": order_id,
                "price": "1.08100",
            },
            key="pending-halt-modify",
        )

        self.assertEqual(response.data["risk_code"], "trading_halted")
        self.assertEqual(
            Order.objects.get(pk=order_id).price,
            Decimal("1.08000"),
        )

    def test_pending_order_cancel_is_idempotent(self):
        created = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "limit",
                "volume": "0.10",
                "price": "1.08000",
            },
            key="pending-idempotent-create",
        )
        order_id = created.data["order"]
        payload = {
            "operation": "cancel_pending_order",
            "order_id": order_id,
        }

        first = self.submit(payload, key="pending-idempotent-cancel")
        second = self.submit(payload, key="pending-idempotent-cancel")

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(
            Order.objects.filter(
                account=self.account,
                status=Order.Status.CANCELLED,
            ).count(),
            1,
        )

    def test_pending_order_cannot_be_modified_after_cancellation(self):
        created = self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": "buy",
                "order_type": "limit",
                "volume": "0.10",
                "price": "1.08000",
            },
            key="pending-inactive-create",
        )
        order_id = created.data["order"]
        self.submit(
            {
                "operation": "cancel_pending_order",
                "order_id": order_id,
            },
            key="pending-inactive-cancel",
        )

        response = self.submit(
            {
                "operation": "modify_pending_order",
                "order_id": order_id,
                "price": "1.08100",
            },
            key="pending-inactive-modify",
        )

        self.assertEqual(response.data["risk_code"], "order_unavailable")

    def test_pending_order_gateway_failure_does_not_leave_an_order(self):
        from apps.gateway.exceptions import GatewayUnavailable

        existing_orders = Order.objects.filter(account=self.account).count()
        with patch(
            "apps.gateway.demo.DemoGateway.place_pending_order",
            side_effect=GatewayUnavailable("Demo order failure"),
        ):
            response = self.submit(
                {
                    "operation": "place_pending_order",
                    "symbol": "EURUSD",
                    "side": "buy",
                    "order_type": "limit",
                    "volume": "0.10",
                    "price": "1.08000",
                },
                key="pending-gateway-failure",
            )

        self.assertEqual(response.data["status"], TradeRequest.Status.FAILED)
        self.assertEqual(
            Order.objects.filter(account=self.account).count(),
            existing_orders,
        )

    def test_new_risk_profile_defaults_to_disabled(self):
        self.account.risk_profile.delete()

        profile = RiskProfile.objects.create(account=self.account)

        self.assertFalse(profile.trading_enabled)


    def place_pending(self, side, order_type, price, key):
        Order.objects.filter(
            account=self.account,
            external_id="DEMO-ORD-2001",
        ).update(status=Order.Status.CANCELLED)
        return self.submit(
            {
                "operation": "place_pending_order",
                "symbol": "EURUSD",
                "side": side,
                "order_type": order_type,
                "price": str(price),
                "volume": "0.10",
            },
            key=key,
        )

    def update_eurusd_quote(self, bid, ask):
        quote = Quote.objects.get(
            account=self.account,
            instrument__symbol="EURUSD",
        )
        quote.bid = Decimal(bid)
        quote.ask = Decimal(ask)
        quote.observed_at = timezone.now()
        with self.captureOnCommitCallbacks(execute=True):
            quote.save()
        return quote

    def test_buy_limit_is_filled_at_ask_and_only_once(self):
        response = self.place_pending(
            Order.Side.BUY,
            Order.OrderType.LIMIT,
            "1.08000",
            "buy-limit-trigger",
        )
        self.assertEqual(response.status_code, 201)
        order = Order.objects.get(pk=response.data["order"])

        self.update_eurusd_quote("1.07990", "1.08000")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.TRIGGERED)
        self.assertEqual(order.rejection_reason, "")
        position = Position.objects.get(
            external_id=f"DEMO-POS-{order.pk.hex[:12].upper()}"
        )
        self.assertEqual(position.side, Position.Side.BUY)
        self.assertEqual(position.open_price, Decimal("1.08000"))
        deal = Deal.objects.get(external_order_id=order.external_id)
        self.assertEqual(deal.entry_type, Deal.EntryType.IN)
        self.assertEqual(deal.price, Decimal("1.08000"))
        trigger_request = TradeRequest.objects.get(
            order=order,
            operation=TradeRequest.Operation.MARKET_BUY,
        )
        self.assertEqual(trigger_request.status, TradeRequest.Status.FILLED)

        gateway = get_gateway(self.account)
        self.assertEqual(
            gateway.process_pending_orders(self.account, order.instrument),
            0,
        )
        self.assertEqual(
            Deal.objects.filter(external_order_id=order.external_id).count(),
            1,
        )

    def test_sell_limit_is_filled_when_bid_reaches_limit(self):
        response = self.place_pending(
            Order.Side.SELL,
            Order.OrderType.LIMIT,
            "1.09000",
            "sell-limit-trigger",
        )
        order = Order.objects.get(pk=response.data["order"])

        self.update_eurusd_quote("1.09000", "1.09010")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.TRIGGERED)
        deal = Deal.objects.get(external_order_id=order.external_id)
        self.assertEqual(deal.side, Deal.Side.SELL)
        self.assertEqual(deal.price, Decimal("1.09000"))

    def test_buy_stop_is_filled_when_ask_reaches_stop(self):
        response = self.place_pending(
            Order.Side.BUY,
            Order.OrderType.STOP,
            "1.09000",
            "buy-stop-trigger",
        )
        order = Order.objects.get(pk=response.data["order"])

        self.update_eurusd_quote("1.08990", "1.09000")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.TRIGGERED)
        position = Position.objects.get(
            external_id=f"DEMO-POS-{order.pk.hex[:12].upper()}"
        )
        self.assertEqual(position.open_price, Decimal("1.09000"))

    def test_sell_stop_is_filled_when_bid_reaches_stop(self):
        response = self.place_pending(
            Order.Side.SELL,
            Order.OrderType.STOP,
            "1.08000",
            "sell-stop-trigger",
        )
        order = Order.objects.get(pk=response.data["order"])

        self.update_eurusd_quote("1.08000", "1.08010")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.TRIGGERED)
        deal = Deal.objects.get(external_order_id=order.external_id)
        self.assertEqual(deal.side, Deal.Side.SELL)
        self.assertEqual(deal.price, Decimal("1.08000"))

    def test_triggered_order_is_rejected_when_actual_margin_is_insufficient(self):
        response = self.place_pending(
            Order.Side.BUY,
            Order.OrderType.LIMIT,
            "1.08000",
            "buy-limit-no-margin",
        )
        order = Order.objects.get(pk=response.data["order"])
        snapshot = self.account.snapshots.first()
        snapshot.free_margin = Decimal("1.00")
        snapshot.save(update_fields=("free_margin",))

        positions_before = Position.objects.filter(
            account=self.account,
            status=Position.Status.OPEN,
        ).count()
        self.update_eurusd_quote("1.07990", "1.08000")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.REJECTED)
        self.assertIn("insufficient_free_margin", order.rejection_reason)
        self.assertEqual(
            Position.objects.filter(
                account=self.account,
                status=Position.Status.OPEN,
            ).count(),
            positions_before,
        )
        trigger_request = TradeRequest.objects.get(
            order=order,
            operation=TradeRequest.Operation.MARKET_BUY,
        )
        self.assertEqual(
            trigger_request.status,
            TradeRequest.Status.RISK_REJECTED,
        )

    def test_halt_pauses_pending_order_until_trading_resumes(self):
        response = self.place_pending(
            Order.Side.BUY,
            Order.OrderType.LIMIT,
            "1.08000",
            "buy-limit-halted",
        )
        order = Order.objects.get(pk=response.data["order"])
        profile = RiskProfile.objects.get(account=self.account)
        profile.is_halted = True
        profile.halt_reason = "Test halt"
        profile.save(update_fields=("is_halted", "halt_reason", "updated_at"))

        self.update_eurusd_quote("1.07990", "1.08000")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertFalse(
            TradeRequest.objects.filter(
                order=order,
                operation=TradeRequest.Operation.MARKET_BUY,
            ).exists()
        )

        profile.is_halted = False
        profile.halt_reason = ""
        profile.save(update_fields=("is_halted", "halt_reason", "updated_at"))
        self.update_eurusd_quote("1.07980", "1.07990")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.TRIGGERED)

    def test_reinitializing_demo_account_preserves_updated_prices(self):
        quote = Quote.objects.get(
            account=self.account,
            instrument__symbol="EURUSD",
        )
        quote.bid = Decimal("1.10000")
        quote.ask = Decimal("1.10020")
        quote.observed_at = timezone.now()
        with self.captureOnCommitCallbacks(execute=True):
            quote.save()

        create_demo_account(self.user)

        quote.refresh_from_db()
        self.assertEqual(quote.bid, Decimal("1.10000"))
        self.assertEqual(quote.ask, Decimal("1.10020"))


    def modify_position_protection(
        self,
        position,
        key,
        **levels,
    ):
        return self.submit(
            {
                "operation": "modify_position_protection",
                "position_id": str(position.pk),
                **levels,
            },
            key=key,
        )

    def test_position_protection_can_update_buy_levels(self):
        position = Position.objects.get(external_id="DEMO-POS-1001")

        response = self.modify_position_protection(
            position,
            "buy-protection-update",
            stop_loss="1.08000",
            take_profit="1.08900",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], TradeRequest.Status.FILLED)
        position.refresh_from_db()
        self.assertEqual(position.stop_loss, Decimal("1.08000"))
        self.assertEqual(position.take_profit, Decimal("1.08900"))
        request = TradeRequest.objects.get(pk=response.data["id"])
        self.assertEqual(request.position_id, position.pk)
        self.assertEqual(request.volume, position.volume)
        self.assertTrue(
            AuditEvent.objects.filter(
                trade_request=request,
                event_type="trade_executed",
            ).exists()
        )

    def test_position_protection_can_update_sell_levels(self):
        position = Position.objects.get(external_id="DEMO-POS-1002")

        response = self.modify_position_protection(
            position,
            "sell-protection-update",
            stop_loss="1.27600",
            take_profit="1.26600",
        )

        self.assertEqual(response.data["status"], TradeRequest.Status.FILLED)
        position.refresh_from_db()
        self.assertEqual(position.stop_loss, Decimal("1.27600"))
        self.assertEqual(position.take_profit, Decimal("1.26600"))

    def test_position_protection_rejects_levels_on_wrong_side_of_market(self):
        position = Position.objects.get(external_id="DEMO-POS-1001")

        response = self.modify_position_protection(
            position,
            "buy-protection-invalid",
            stop_loss="1.08500",
        )

        self.assertEqual(response.data["status"], TradeRequest.Status.RISK_REJECTED)
        self.assertEqual(response.data["risk_code"], "invalid_stop_loss")
        position.refresh_from_db()
        self.assertEqual(position.stop_loss, Decimal("1.07800"))

    def test_position_protection_rejects_stale_quote(self):
        position = Position.objects.get(external_id="DEMO-POS-1001")
        Quote.objects.filter(
            account=self.account,
            instrument=position.instrument,
        ).update(observed_at=timezone.now() - timedelta(hours=1))

        response = self.modify_position_protection(
            position,
            "buy-protection-stale",
            stop_loss="1.08000",
        )

        self.assertEqual(response.data["risk_code"], "quote_stale")
        position.refresh_from_db()
        self.assertEqual(position.stop_loss, Decimal("1.07800"))

    def test_halted_account_allows_only_tighter_position_protection(self):
        position = Position.objects.get(external_id="DEMO-POS-1001")
        RiskProfile.objects.filter(account=self.account).update(is_halted=True)

        response = self.modify_position_protection(
            position,
            "buy-protection-tighten-during-halt",
            stop_loss="1.08000",
        )

        self.assertEqual(response.data["status"], TradeRequest.Status.FILLED)
        position.refresh_from_db()
        self.assertEqual(position.stop_loss, Decimal("1.08000"))

    def test_halted_account_rejects_weaker_or_removed_protection(self):
        position = Position.objects.get(external_id="DEMO-POS-1001")
        RiskProfile.objects.filter(account=self.account).update(is_halted=True)

        weaker = self.modify_position_protection(
            position,
            "buy-protection-weaken-during-halt",
            stop_loss="1.07700",
        )
        clear = self.modify_position_protection(
            position,
            "buy-protection-clear-during-halt",
            stop_loss=None,
        )

        self.assertEqual(
            weaker.data["risk_code"],
            "protection_weakening_blocked",
        )
        self.assertEqual(
            clear.data["risk_code"],
            "protection_weakening_blocked",
        )
        position.refresh_from_db()
        self.assertEqual(position.stop_loss, Decimal("1.07800"))

    def test_risk_profile_can_require_protection_levels_to_remain_set(self):
        position = Position.objects.get(external_id="DEMO-POS-1001")
        RiskProfile.objects.filter(account=self.account).update(
            require_stop_loss=True,
            require_take_profit=True,
        )

        response = self.modify_position_protection(
            position,
            "buy-protection-required",
            stop_loss=None,
        )

        self.assertEqual(response.data["risk_code"], "stop_loss_required")
        position.refresh_from_db()
        self.assertEqual(position.stop_loss, Decimal("1.07800"))

    def test_closed_position_cannot_be_modified(self):
        position = Position.objects.get(external_id="DEMO-POS-1001")
        position.status = Position.Status.CLOSED
        position.save(update_fields=("status",))

        response = self.modify_position_protection(
            position,
            "closed-position-protection",
            stop_loss="1.08000",
        )

        self.assertEqual(response.data["risk_code"], "position_unavailable")
        position.refresh_from_db()
        self.assertEqual(position.stop_loss, Decimal("1.07800"))

    def test_position_protection_does_not_allow_cross_account_access(self):
        other_account, _ = create_demo_account(self.other_user)
        foreign_position = Position.objects.get(
            account=other_account,
            external_id="DEMO-POS-1001",
        )

        response = self.modify_position_protection(
            foreign_position,
            "foreign-position-protection",
            stop_loss="1.08000",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.data["detail"],
            "Position not found for this account.",
        )

    def test_position_protection_is_idempotent(self):
        position = Position.objects.get(external_id="DEMO-POS-1001")
        payload = {
            "operation": "modify_position_protection",
            "position_id": str(position.pk),
            "stop_loss": "1.08000",
        }

        first = self.submit(payload, key="buy-protection-idempotent")
        second = self.submit(payload, key="buy-protection-idempotent")

        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(
            TradeRequest.objects.filter(
                idempotency_key="buy-protection-idempotent"
            ).count(),
            1,
        )

    def test_position_protection_gateway_failure_keeps_original_levels(self):
        from apps.gateway.exceptions import GatewayUnavailable

        position = Position.objects.get(external_id="DEMO-POS-1001")
        with patch(
            "apps.gateway.demo.DemoGateway.modify_position_protection",
            side_effect=GatewayUnavailable("Protection update failed"),
        ):
            response = self.modify_position_protection(
                position,
                "buy-protection-gateway-failure",
                stop_loss="1.08000",
            )

        self.assertEqual(response.data["status"], TradeRequest.Status.FAILED)
        position.refresh_from_db()
        self.assertEqual(position.stop_loss, Decimal("1.07800"))
