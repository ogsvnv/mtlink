from datetime import datetime, timedelta
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.services import create_demo_account
from apps.journal.models import JournalEvent
from apps.trading.models import AuditEvent


User = get_user_model()


class AccountJournalApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="journal-user",
            password="test-password",
        )
        self.other_user = User.objects.create_user(
            username="journal-other",
            password="test-password",
        )
        self.account, _ = create_demo_account(self.user)
        self.other_account, _ = create_demo_account(self.other_user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.url = f"/api/v1/accounts/{self.account.pk}/journal/"

    def create_event(self, *, minutes, **overrides):
        values = {
            "user": self.user,
            "account": self.account,
            "occurred_at": timezone.now() - timedelta(minutes=minutes),
            "level": JournalEvent.Level.INFO,
            "subsystem": JournalEvent.Subsystem.TRADE,
            "source": JournalEvent.Source.MTLINK,
            "code": "trade.test",
            "message": "Test journal event",
            "metadata": {},
        }
        values.update(overrides)
        return JournalEvent.objects.create(**values)

    def test_journal_requires_authentication(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.url)

        self.assertIn(response.status_code, (401, 403))

    def test_journal_is_limited_to_the_selected_accounts_owner(self):
        response = self.client.get(
            f"/api/v1/accounts/{self.other_account.pk}/journal/"
        )

        self.assertEqual(response.status_code, 404)

    def test_journal_filters_by_subsystem_and_level(self):
        self.create_event(minutes=3, subsystem=JournalEvent.Subsystem.NETWORK)
        self.create_event(minutes=2, level=JournalEvent.Level.WARNING)
        self.create_event(minutes=1, subsystem=JournalEvent.Subsystem.TRADE)

        response = self.client.get(
            self.url,
            {"subsystem": "trade", "level": "info"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(response.data["results"][0]["subsystem"], "trade")

    def test_journal_uses_exclusive_end_and_inclusive_start(self):
        now = timezone.now()
        start = now - timedelta(minutes=1)
        self.create_event(minutes=0, occurred_at=now)
        self.create_event(minutes=1, occurred_at=start)

        response = self.client.get(
            self.url,
            {
                "from": start.isoformat(),
                "to": now.isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(
            datetime.fromisoformat(
                response.data["results"][0]["occurred_at"].replace("Z", "+00:00")
            ),
            start,
        )

    def test_invalid_date_range_is_rejected(self):
        now = timezone.now()

        response = self.client.get(
            self.url,
            {
                "from": now.isoformat(),
                "to": (now - timedelta(minutes=1)).isoformat(),
            },
        )

        self.assertEqual(response.status_code, 400)

    def test_cursor_pagination_returns_next_page(self):
        for minutes in range(5):
            self.create_event(minutes=minutes)

        first = self.client.get(self.url, {"page_size": 2})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(len(first.data["results"]), 2)
        self.assertIsNotNone(first.data["next"])

        next_url = urlsplit(first.data["next"])
        second = self.client.get(f"{next_url.path}?{next_url.query}")
        self.assertEqual(second.status_code, 200)
        self.assertEqual(len(second.data["results"]), 2)
        self.assertNotEqual(
            first.data["results"][0]["id"],
            second.data["results"][0]["id"],
        )

    def test_audit_event_is_mirrored_to_journal_after_commit(self):
        with self.captureOnCommitCallbacks(execute=True):
            AuditEvent.objects.create(
                account=self.account,
                actor=self.user,
                event_type="trade_execution_failed",
                details={"password": "do-not-store", "code": "gateway_failed"},
            )

        event = JournalEvent.objects.get(
            account=self.account,
            code="audit.trade_execution_failed",
        )
        self.assertEqual(event.subsystem, JournalEvent.Subsystem.TRADE)
        self.assertEqual(event.level, JournalEvent.Level.WARNING)
        self.assertEqual(event.metadata["password"], "[redacted]")


@override_settings(MT5_ADAPTER_API_TOKEN="journal-test-adapter-token")
class InternalJournalIngestApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="journal-ingest-user",
            password="test-password",
        )
        self.account, _ = create_demo_account(self.user)
        self.client = APIClient()
        self.url = (
            f"/api/v1/internal/accounts/{self.account.pk}/journal-events/"
        )

    def event(self, event_id="adapter-event-1"):
        return {
            "source_event_id": event_id,
            "occurred_at": "2026-12-23T15:46:35.093Z",
            "level": "info",
            "subsystem": "trade",
            "code": "mt5.order.filled",
            "message": "order #34609297 buy 100.00 / 100.00 XAGEUR at 38.761 done",
            "correlation_id": "34609297",
            "metadata": {
                "login": "158040",
                "server": "GerchikCo-MT5",
                "symbol": "XAGEUR",
                "volume": "100.00",
                "price": "38.761",
                "password": "must-not-be-stored",
            },
        }

    def authorize(self):
        self.client.credentials(
            HTTP_AUTHORIZATION="Bearer journal-test-adapter-token"
        )

    def test_internal_ingest_requires_bearer_token(self):
        response = self.client.post(
            self.url,
            {"events": [self.event()]},
            format="json",
        )

        self.assertEqual(response.status_code, 401)

    def test_internal_ingest_creates_events_and_redacts_secrets(self):
        self.authorize()

        response = self.client.post(
            self.url,
            {"events": [self.event()]},
            format="json",
        )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(
            response.data,
            {"accepted": 1, "created": 1, "duplicates": 0},
        )
        event = JournalEvent.objects.get(source_event_id="adapter-event-1")
        self.assertEqual(event.metadata["password"], "[redacted]")
        self.assertEqual(event.account, self.account)
        self.assertEqual(event.user, self.user)

    def test_internal_ingest_is_idempotent(self):
        self.authorize()
        payload = {"events": [self.event()]}

        first = self.client.post(self.url, payload, format="json")
        second = self.client.post(self.url, payload, format="json")

        self.assertEqual(first.data["created"], 1)
        self.assertEqual(second.data["created"], 0)
        self.assertEqual(second.data["duplicates"], 1)
        self.assertEqual(
            JournalEvent.objects.filter(
                source_event_id="adapter-event-1"
            ).count(),
            1,
        )

    def test_duplicate_delivery_with_new_receive_time_is_idempotent(self):
        self.authorize()
        first_event = self.event()
        first_event["occurred_at"] = "2026-12-23T15:46:35.093Z"
        second_event = self.event()
        second_event["occurred_at"] = "2026-12-23T15:47:01.000Z"

        first = self.client.post(
            self.url,
            {"events": [first_event]},
            format="json",
        )
        second = self.client.post(
            self.url,
            {"events": [second_event]},
            format="json",
        )

        self.assertEqual(first.data["created"], 1)
        self.assertEqual(second.data["duplicates"], 1)
        self.assertEqual(
            JournalEvent.objects.filter(
                source_event_id="adapter-event-1"
            ).count(),
            1,
        )

    def test_reusing_event_id_with_different_payload_returns_conflict(self):
        self.authorize()
        self.client.post(
            self.url,
            {"events": [self.event()]},
            format="json",
        )
        changed = self.event()
        changed["message"] = "different event payload"

        response = self.client.post(
            self.url,
            {"events": [changed]},
            format="json",
        )

        self.assertEqual(response.status_code, 409)

    def test_internal_ingest_rejects_more_than_100_events(self):
        self.authorize()
        events = [self.event(f"adapter-event-{index}") for index in range(101)]

        response = self.client.post(
            self.url,
            {"events": events},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(JournalEvent.objects.count(), 0)
