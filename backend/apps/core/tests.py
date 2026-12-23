from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import OperationalError
from django.test import Client, TestCase
from django.urls import reverse


class HealthEndpointTests(TestCase):
    def test_health_returns_ok_without_database_dependency(self):
        response = self.client.get(reverse("health"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"status": "ok", "service": "mtlink-api"},
        )

    def test_ready_reports_database_connection(self):
        response = self.client.get(reverse("ready"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"status": "ready", "database": "available"},
        )

    @patch("apps.core.views.connection.cursor", side_effect=OperationalError)
    def test_ready_reports_database_failure(self, _cursor):
        response = self.client.get(reverse("ready"))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(),
            {"status": "not_ready", "database": "unavailable"},
        )


class CsrfTrustedOriginsTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="csrf-user",
            password="test-password",
        )

    def _post_demo_account(self, origin):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        csrf_response = client.get(reverse("csrf"))
        csrf_token = csrf_response.cookies["csrftoken"].value

        return client.post(
            "/api/v1/accounts/demo/",
            data="{}",
            content_type="application/json",
            HTTP_ORIGIN=origin,
            HTTP_X_CSRFTOKEN=csrf_token,
        )

    def test_frontend_origin_is_trusted_for_session_requests(self):
        response = self._post_demo_account("http://localhost:5173")

        self.assertEqual(response.status_code, 201)

    def test_untrusted_origin_is_rejected(self):
        response = self._post_demo_account("https://attacker.example")

        self.assertEqual(response.status_code, 403)
