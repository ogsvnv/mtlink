from decimal import Decimal
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.accounts.services import create_demo_account
from apps.market.models import Quote


class QuotePriceConstraintTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.create_user(
            username="quote-constraint-user",
            password="test-password",
        )
        account, _ = create_demo_account(user)
        self.quote = account.quotes.first()

    def test_bid_must_be_positive(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Quote.objects.filter(pk=self.quote.pk).update(bid=Decimal("0"))

    def test_ask_must_be_positive(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Quote.objects.filter(pk=self.quote.pk).update(ask=Decimal("0"))
