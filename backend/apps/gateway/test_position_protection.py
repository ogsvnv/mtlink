from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.accounts.services import create_demo_account
from apps.gateway.registry import get_gateway
from apps.market.models import Quote
from apps.trading.models import AuditEvent, Deal, Position


class DemoPositionProtectionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="protection")
        self.account, _ = create_demo_account(self.user)
        self.gateway = get_gateway(self.account)
        self.quote = Quote.objects.get(account=self.account, instrument__symbol="EURUSD")
        self.position = Position.objects.filter(
            account=self.account, instrument=self.quote.instrument,
            status=Position.Status.OPEN,
        ).first()
        Position.objects.filter(account=self.account).exclude(
            pk=self.position.pk
        ).update(stop_loss=None, take_profit=None)

    def test_buy_stop_loss_closes_once_at_bid(self):
        self.position.side = Position.Side.BUY
        self.position.stop_loss = self.quote.bid
        self.position.take_profit = None
        self.position.save()
        before = Deal.objects.filter(account=self.account).count()
        self.assertEqual(self.gateway.process_position_protection(
            self.account, self.quote.instrument), 1)
        self.assertEqual(self.gateway.process_position_protection(
            self.account, self.quote.instrument), 0)
        self.position.refresh_from_db()
        self.assertEqual(self.position.status, Position.Status.CLOSED)
        self.assertEqual(Deal.objects.filter(account=self.account).count(), before + 1)
        event = AuditEvent.objects.get(account=self.account, event_type="position_protection_triggered")
        self.assertEqual(event.details["reason"], "stop_loss")
        self.assertEqual(Decimal(event.details["price"]), self.quote.bid)

    def test_sell_take_profit_uses_ask(self):
        self.position.side = Position.Side.SELL
        self.position.stop_loss = None
        self.position.take_profit = self.quote.ask
        self.position.save()
        self.assertEqual(self.gateway.process_position_protection(
            self.account, self.quote.instrument), 1)
        event = AuditEvent.objects.get(account=self.account, event_type="position_protection_triggered")
        self.assertEqual(event.details["reason"], "take_profit")
        self.assertEqual(Decimal(event.details["price"]), self.quote.ask)

    def test_no_trigger_inside_levels(self):
        self.position.side = Position.Side.BUY
        self.position.stop_loss = self.quote.bid - Decimal("0.01")
        self.position.take_profit = self.quote.ask + Decimal("0.01")
        self.position.save()
        self.assertEqual(self.gateway.process_position_protection(
            self.account, self.quote.instrument), 0)

    def test_quote_change_triggers_after_commit(self):
        self.position.side = Position.Side.BUY
        self.position.stop_loss = self.quote.bid - Decimal("0.001")
        self.position.take_profit = None
        self.position.save()
        with self.captureOnCommitCallbacks(execute=True):
            self.quote.bid -= Decimal("0.002")
            self.quote.save(update_fields=("bid",))
        self.position.refresh_from_db()
        self.assertEqual(self.position.status, Position.Status.CLOSED)
