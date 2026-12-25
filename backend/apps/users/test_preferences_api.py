from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from apps.users.models import UserPreference


User = get_user_model()


class UserPreferencesApiTests(TestCase):
    url = "/api/v1/auth/preferences/"

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="preferences-user",
            password="strong-test-password-2026",
        )
        self.client.force_login(self.user)

    def test_get_creates_default_preferences(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "default_timeframe": "M5",
                "default_chart_type": "candles",
                "show_market_watch": True,
            },
        )
        self.assertTrue(
            UserPreference.objects.filter(user=self.user).exists()
        )

    def test_patch_updates_preferences(self):
        response = self.client.patch(
            self.url,
            data={
                "default_timeframe": "H1",
                "default_chart_type": "line",
                "show_market_watch": False,
            },
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["default_timeframe"], "H1")
        self.assertEqual(response.json()["default_chart_type"], "line")
        self.assertFalse(response.json()["show_market_watch"])

        stored = UserPreference.objects.get(user=self.user)
        self.assertEqual(stored.default_timeframe, "H1")
        self.assertEqual(stored.default_chart_type, "line")
        self.assertFalse(stored.show_market_watch)

    def test_patch_rejects_invalid_values(self):
        response = self.client.patch(
            self.url,
            data={"default_timeframe": "M2"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("default_timeframe", response.json())

    def test_preferences_require_authentication(self):
        self.client.logout()

        response = self.client.get(self.url)

        self.assertIn(response.status_code, (401, 403))
