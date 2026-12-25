from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from apps.advisors.models import AdvisorScript


User = get_user_model()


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

    def create_script(self, name="SMA", code="class Advisor:\n    pass\n"):
        return self.client.post(
            self.url,
            {"name": name, "code": code},
            content_type="application/json",
        )

    def test_create_stores_source_in_database(self):
        response = self.create_script()

        self.assertEqual(response.status_code, 201)
        script = AdvisorScript.objects.get()
        self.assertEqual(script.user, self.user)
        self.assertEqual(script.code, "class Advisor:\n    pass\n")
        self.assertEqual(response.json()["id"], str(script.id))
        self.assertEqual(script.size_bytes, len(script.code.encode("utf-8")))

    def test_identical_source_reuses_library_entry(self):
        first = self.create_script(name="SMA")
        second = self.create_script(name="Another name")

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(AdvisorScript.objects.count(), 1)

    def test_library_is_scoped_to_current_user(self):
        own = self.create_script()
        self.client.force_login(self.other_user)
        self.create_script(name="Other SMA", code="value = 2\n")

        self.client.force_login(self.user)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.json()["results"]],
            [own.json()["id"]],
        )

    def test_rejects_null_character_in_name(self):
        response = self.create_script(name="SMA\\x00")

        self.assertEqual(response.status_code, 400)
        self.assertIn("name", response.json())

    def test_rejects_lone_surrogate_in_name(self):
        response = self.create_script(name="SMA\\ud800")

        self.assertEqual(response.status_code, 400)
        self.assertIn("name", response.json())

    def test_rejects_invalid_python_syntax(self):
        response = self.create_script(code="def broken(:\n")

        self.assertEqual(response.status_code, 400)
        self.assertIn("code", response.json())

    def test_rejects_empty_source(self):
        response = self.create_script(code="  \n")

        self.assertEqual(response.status_code, 400)

    def test_rejects_null_character(self):
        response = self.create_script(code="value = 1\x00\n")

        self.assertEqual(response.status_code, 400)

    def test_rejects_lone_unicode_surrogate(self):
        response = self.create_script(code="\ud800")

        self.assertEqual(response.status_code, 400)
        self.assertIn("code", response.json())

    def test_rejects_source_over_size_limit(self):
        response = self.create_script(code=f"value = '{'x' * (256 * 1024)}'\n")

        self.assertEqual(response.status_code, 400)

    def test_stores_code_without_executing_it(self):
        source = 'raise RuntimeError("must not execute during upload")\n'
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(AdvisorScript.objects.get().code, source)

    def test_api_requires_authentication(self):
        self.client.logout()

        response = self.client.get(self.url)

        self.assertIn(response.status_code, (401, 403))
