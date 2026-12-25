from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from apps.advisors.models import AdvisorFile


User = get_user_model()


class AdvisorFileApiTests(TestCase):
    url = "/api/v1/advisors/files/"

    def setUp(self):
        self.media_dir = TemporaryDirectory()
        self.addCleanup(self.media_dir.cleanup)
        self.settings_override = override_settings(MEDIA_ROOT=self.media_dir.name)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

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

    @staticmethod
    def upload(name="sma.py", content=b"class Advisor: pass\n", title="SMA"):
        return SimpleUploadedFile(name, content, content_type="text/x-python")

    def test_upload_creates_user_owned_file(self):
        response = self.client.post(
            self.url,
            {"file": self.upload(), "name": "My SMA"},
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["name"], "My SMA")
        self.assertEqual(response.json()["filename"].rsplit(".", 1)[-1], "py")
        stored = AdvisorFile.objects.get()
        self.assertEqual(stored.user, self.user)
        self.assertTrue(stored.file.storage.exists(stored.file.name))

    def test_identical_upload_reuses_existing_file(self):
        first = self.client.post(self.url, {"file": self.upload()})
        second = self.client.post(self.url, {"file": self.upload("copy.adv")})

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(AdvisorFile.objects.count(), 1)

    def test_list_only_returns_current_users_files(self):
        own = self.client.post(self.url, {"file": self.upload()})
        self.client.force_login(self.other_user)
        self.client.post(self.url, {"file": self.upload("other.py")})

        self.client.force_login(self.user)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.json()["results"]],
            [own.json()["id"]],
        )

    def test_rejects_unsupported_extension(self):
        response = self.client.post(
            self.url,
            {"file": self.upload("strategy.exe")},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("file", response.json())

    def test_rejects_non_utf8_source(self):
        response = self.client.post(
            self.url,
            {"file": self.upload(content=b"\xff\xfe")},
        )

        self.assertEqual(response.status_code, 400)

    def test_rejects_empty_file(self):
        response = self.client.post(
            self.url,
            {"file": self.upload(content=b"")},
        )

        self.assertEqual(response.status_code, 400)

    def test_rejects_files_over_size_limit(self):
        response = self.client.post(
            self.url,
            {"file": self.upload(content=b"x" * (256 * 1024 + 1))},
        )

        self.assertEqual(response.status_code, 400)

    def test_api_requires_authentication(self):
        self.client.logout()

        response = self.client.get(self.url)

        self.assertIn(response.status_code, (401, 403))
