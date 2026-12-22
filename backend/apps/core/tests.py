from unittest.mock import patch

from django.db import OperationalError
from django.test import TestCase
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
