from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from rest_framework.exceptions import ParseError

from apps.advisors.models import AdvisorScript
from apps.advisors.parsers import (
    AdvisorJSONParser,
    MAX_ADVISOR_REQUEST_SIZE,
)


User = get_user_model()

VALID_ADVISOR_SOURCE = """SDK_VERSION = "0.1"
NAME = "SMA crossover"
VERSION = "1.2.0"
PARAMETER_SCHEMA = {
    "fast_period": {"type": "integer", "default": 10, "minimum": 1},
}

class Advisor:
    def __init__(self):
        pass

    def on_bar(self, close):
        return None
"""


class AdvisorLibraryApiTests(TestCase):
    url = "/api/v1/advisors/library/"

    def setUp(self):
        self.user = User.objects.create_user(
            username="advisor-user",
            password="strong-test-password-2026",
        )
        self.other_user = User.objects.create_user(
            username="other-advisor-user",
            password="strong-test-password-2026",
        )
        self.client = Client()
        self.client.force_login(self.user)

    def create_script(self, code=VALID_ADVISOR_SOURCE):
        return self.client.post(
            self.url,
            {"code": code},
            content_type="application/json",
        )

    def test_create_stores_valid_advisor_and_version(self):
        response = self.create_script()

        self.assertEqual(response.status_code, 201)
        script = AdvisorScript.objects.get()
        self.assertEqual(script.user, self.user)
        self.assertEqual(script.name, "SMA crossover")
        self.assertEqual(script.version, "1.2.0")
        self.assertEqual(script.code, VALID_ADVISOR_SOURCE)
        self.assertEqual(response.json()["id"], str(script.id))
        self.assertEqual(response.json()["version"], "1.2.0")
        self.assertEqual(script.size_bytes, len(script.code.encode("utf-8")))

    def test_rejects_missing_developer_version(self):
        source = VALID_ADVISOR_SOURCE.replace('VERSION = "1.2.0"\n', "")
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 400)
        self.assertIn("VERSION", response.json()["code"][0])

    def test_same_advisor_name_can_have_distinct_developer_versions(self):
        first = self.create_script()
        second_source = VALID_ADVISOR_SOURCE.replace(
            'VERSION = "1.2.0"',
            'VERSION = "2.0.0"',
        )
        second = self.create_script(code=second_source)

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertNotEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(
            set(AdvisorScript.objects.values_list("version", flat=True)),
            {"1.2.0", "2.0.0"},
        )

    def test_identical_source_reuses_library_entry(self):
        first = self.create_script()
        second = self.create_script()

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(AdvisorScript.objects.count(), 1)

    def test_library_is_scoped_to_current_user(self):
        own = self.create_script()
        self.client.force_login(self.other_user)
        self.create_script(
            code=VALID_ADVISOR_SOURCE.replace("SMA crossover", "Other advisor")
        )

        self.client.force_login(self.user)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.json()["results"]],
            [own.json()["id"]],
        )

    def test_list_contains_name_version_and_created_at(self):
        self.create_script()

        response = self.client.get(self.url)
        item = response.json()["results"][0]

        self.assertEqual(item["name"], "SMA crossover")
        self.assertEqual(item["version"], "1.2.0")
        self.assertIn("created_at", item)

    def test_delete_removes_advisor_from_current_users_library(self):
        created = self.create_script()

        response = self.client.delete(f"{self.url}{created.json()['id']}/")

        self.assertEqual(response.status_code, 204)
        self.assertFalse(AdvisorScript.objects.exists())

    def test_user_cannot_delete_another_users_advisor(self):
        self.client.force_login(self.other_user)
        created = self.create_script()

        self.client.force_login(self.user)
        response = self.client.delete(f"{self.url}{created.json()['id']}/")

        self.assertEqual(response.status_code, 404)
        self.assertTrue(AdvisorScript.objects.filter(pk=created.json()["id"]).exists())

    def test_rejects_invalid_python_syntax(self):
        response = self.create_script(code="def broken(:\n")

        self.assertEqual(response.status_code, 400)
        self.assertIn("code", response.json())

    def test_rejects_missing_required_metadata(self):
        response = self.create_script(code="class Advisor:\n    pass\n")

        self.assertEqual(response.status_code, 400)
        self.assertIn("SDK_VERSION", response.json()["code"][0])

    def test_rejects_invalid_unicode_in_advisor_name(self):
        source = VALID_ADVISOR_SOURCE.replace(
            'NAME = "SMA crossover"',
            r'NAME = "\ud800"',
        )
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 400)
        self.assertIn("NAME", response.json()["code"][0])

    def test_rejects_invalid_unicode_in_developer_version(self):
        source = VALID_ADVISOR_SOURCE.replace(
            'VERSION = "1.2.0"',
            r'VERSION = "\ud800"',
        )
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 400)
        self.assertIn("VERSION", response.json()["code"][0])

    def test_rejects_unsupported_sdk_version(self):
        source = VALID_ADVISOR_SOURCE.replace(
            'SDK_VERSION = "0.1"',
            'SDK_VERSION = "9.9"',
        )
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 400)
        self.assertIn("Неподдерживаемая", response.json()["code"][0])

    def test_rejects_missing_on_bar_method(self):
        source = VALID_ADVISOR_SOURCE.replace(
            "    def on_bar(self, close):\n        return None\n",
            "",
        )
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 400)
        self.assertIn("on_bar", response.json()["code"][0])

    def test_rejects_invalid_parameter_schema(self):
        source = VALID_ADVISOR_SOURCE.replace(
            '"fast_period": {"type": "integer", "default": 10, "minimum": 1},',
            '"fast_period": 10,',
        )
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 400)
        self.assertIn("PARAMETER_SCHEMA", response.json()["code"][0])

    def test_rejects_empty_source(self):
        response = self.create_script(code="  \n")

        self.assertEqual(response.status_code, 400)

    def test_rejects_null_character(self):
        response = self.create_script(code=VALID_ADVISOR_SOURCE + "\x00")

        self.assertEqual(response.status_code, 400)

    def test_rejects_lone_unicode_surrogate(self):
        response = self.create_script(code=VALID_ADVISOR_SOURCE + "\ud800")

        self.assertEqual(response.status_code, 400)
        self.assertIn("code", response.json())

    def test_rejects_source_over_size_limit(self):
        response = self.create_script(
            code=VALID_ADVISOR_SOURCE + ("#" * (256 * 1024))
        )

        self.assertEqual(response.status_code, 400)

    def test_rejects_oversized_json_request_body(self):
        body = b'{"code":"' + (b"x" * MAX_ADVISOR_REQUEST_SIZE) + b'"}'

        response = self.client.generic(
            "POST",
            self.url,
            body,
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(AdvisorScript.objects.count(), 0)

    def test_parser_bounds_body_without_content_length(self):
        class ReadTrackingStream(BytesIO):
            requested_size = None

            def read(self, size=-1):
                self.requested_size = size
                return super().read(size)

        stream = ReadTrackingStream(b"x" * (MAX_ADVISOR_REQUEST_SIZE + 10))
        parser = AdvisorJSONParser()

        with self.assertRaises(ParseError):
            parser.parse(
                stream,
                parser_context={
                    "request": SimpleNamespace(META={}),
                    "encoding": "utf-8",
                },
            )

        self.assertEqual(stream.requested_size, MAX_ADVISOR_REQUEST_SIZE + 1)
        self.assertEqual(stream.tell(), MAX_ADVISOR_REQUEST_SIZE + 1)

    def test_stores_source_without_executing_it(self):
        source = VALID_ADVISOR_SOURCE + '\nraise RuntimeError("must not execute")\n'
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(AdvisorScript.objects.get().code, source)

    def test_enforces_per_user_storage_quota(self):
        first = self.create_script()
        self.assertEqual(first.status_code, 201)

        used_bytes = len(VALID_ADVISOR_SOURCE.encode("utf-8"))
        with patch(
            "apps.advisors.views.MAX_USER_ADVISOR_STORAGE",
            used_bytes + 1,
        ):
            response = self.create_script(
                code=VALID_ADVISOR_SOURCE + "# additional source\n"
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("detail", response.json())
        self.assertEqual(AdvisorScript.objects.count(), 1)

    def test_enforces_per_user_script_count_quota(self):
        first = self.create_script()
        self.assertEqual(first.status_code, 201)

        with patch("apps.advisors.views.MAX_USER_ADVISOR_SCRIPTS", 1):
            response = self.create_script(
                code=VALID_ADVISOR_SOURCE.replace(
                    "SMA crossover",
                    "Second advisor",
                )
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(AdvisorScript.objects.count(), 1)

    def test_duplicate_script_is_returned_at_script_count_limit(self):
        first = self.create_script()
        self.assertEqual(first.status_code, 201)

        with patch("apps.advisors.views.MAX_USER_ADVISOR_SCRIPTS", 1):
            duplicate = self.create_script()

        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(duplicate.json()["id"], first.json()["id"])

    def test_api_requires_authentication(self):
        self.client.logout()

        response = self.client.get(self.url)

        self.assertIn(response.status_code, (401, 403))
