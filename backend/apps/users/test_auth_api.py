from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings


User = get_user_model()

VALID_PASSWORD = "strong-test-password-2026"


class AuthApiTestCase(TestCase):
    def setUp(self):
        # Lимит попыток использует общий кэш; тесты не должны влиять друг на друга.
        cache.clear()
        self.client = Client()

    def csrf_token(self):
        response = self.client.get("/api/v1/csrf/")
        self.assertEqual(response.status_code, 200)
        return response.cookies["csrftoken"].value

    def post_json(self, url, payload):
        return self.client.post(
            url,
            data=payload,
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )

    def csrf_client(self):
        # Тестовый клиент с включённой проверкой CSRF: по умолчанию Django
        # отключает её для тестов, и это поведение нужно обойти явно.
        return Client(enforce_csrf_checks=True)


class RegistrationTests(AuthApiTestCase):
    url = "/api/v1/auth/register/"

    def test_register_creates_regular_user(self):
        response = self.post_json(
            self.url,
            {"username": "new-user", "password": VALID_PASSWORD},
        )

        self.assertEqual(response.status_code, 201)
        user = User.objects.get(username="new-user")
        self.assertNotEqual(user.password, VALID_PASSWORD)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(response.json()["username"], "new-user")
        self.assertFalse(response.json()["is_staff"])
        self.assertNotIn("password", response.json())

    def test_register_ignores_admin_flags(self):
        response = self.post_json(
            self.url,
            {
                "username": "flag-user",
                "password": VALID_PASSWORD,
                "is_staff": True,
                "is_superuser": True,
            },
        )

        self.assertEqual(response.status_code, 201)
        user = User.objects.get(username="flag-user")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_register_rejects_duplicate_username(self):
        User.objects.create_user(username="taken-user", password=VALID_PASSWORD)

        response = self.post_json(
            self.url,
            {"username": "Taken-User", "password": VALID_PASSWORD},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("username", response.json())
        self.assertEqual(User.objects.filter(username__iexact="taken-user").count(), 1)

    def test_register_rejects_weak_password(self):
        response = self.post_json(
            self.url,
            {"username": "weak-user", "password": "12345678"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.json())
        self.assertFalse(User.objects.filter(username="weak-user").exists())

    def test_register_rejects_password_similar_to_username(self):
        # UserAttributeSimilarityValidator должен видеть candidate username,
        # иначе пароль, совпадающий с именем пользователя, проходит проверку.
        response = self.post_json(
            self.url,
            {"username": "SimilarPass2026", "password": "SimilarPass2026"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.json())
        self.assertFalse(User.objects.filter(username="SimilarPass2026").exists())

    def test_register_rejects_invalid_username(self):
        response = self.post_json(
            self.url,
            {"username": "bad user name!", "password": VALID_PASSWORD},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("username", response.json())

    def test_register_accepts_valid_csrf_token(self):
        client = self.csrf_client()
        token = client.get("/api/v1/csrf/").cookies["csrftoken"].value

        response = client.post(
            self.url,
            data={"username": "csrf-ok-user", "password": VALID_PASSWORD},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(User.objects.filter(username="csrf-ok-user").exists())

    def test_register_requires_csrf_token(self):
        client = self.csrf_client()

        response = client.post(
            self.url,
            data={"username": "csrf-user", "password": VALID_PASSWORD},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(User.objects.filter(username="csrf-user").exists())


class LoginTests(AuthApiTestCase):
    url = "/api/v1/auth/login/"

    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            username="login-user",
            password=VALID_PASSWORD,
        )

    def test_login_success_sets_session_and_me_works(self):
        response = self.post_json(
            self.url,
            {"username": "login-user", "password": VALID_PASSWORD},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["username"], "login-user")
        self.assertNotIn("password", response.json())

        me = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["id"], str(self.user.pk))

    def test_login_with_wrong_password_is_neutral(self):
        response = self.post_json(
            self.url,
            {"username": "login-user", "password": "wrong-password"},
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid credentials.")

    def test_login_with_unknown_user_is_neutral(self):
        response = self.post_json(
            self.url,
            {"username": "missing-user", "password": VALID_PASSWORD},
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid credentials.")

    def test_login_with_inactive_user_is_rejected(self):
        self.user.is_active = False
        self.user.save(update_fields=("is_active",))

        response = self.post_json(
            self.url,
            {"username": "login-user", "password": VALID_PASSWORD},
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid credentials.")

    def test_login_requires_csrf_token(self):
        client = self.csrf_client()

        response = client.post(
            self.url,
            data={"username": "login-user", "password": VALID_PASSWORD},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)


class LogoutTests(AuthApiTestCase):
    url = "/api/v1/auth/logout/"

    def test_logout_requires_authentication(self):
        response = self.post_json(self.url, {})

        self.assertIn(response.status_code, (401, 403))

    def test_logout_clears_session(self):
        self.client.force_login(self._create_user())

        response = self.post_json(self.url, {})
        self.assertEqual(response.status_code, 204)

        me = self.client.get("/api/v1/auth/me/")
        self.assertIn(me.status_code, (401, 403))

    def _create_user(self):
        return User.objects.create_user(
            username="logout-user",
            password=VALID_PASSWORD,
        )


class CurrentUserTests(AuthApiTestCase):
    url = "/api/v1/auth/me/"

    def test_me_requires_authentication(self):
        response = self.client.get(self.url)

        self.assertIn(response.status_code, (401, 403))

    def test_me_returns_current_user(self):
        user = User.objects.create_user(
            username="me-user",
            password=VALID_PASSWORD,
        )
        self.client.force_login(user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], str(user.pk))
        self.assertEqual(response.json()["username"], "me-user")
        self.assertNotIn("password", response.json())


@override_settings(AUTH_ATTEMPT_THROTTLE_RATE="3/min")
class AuthThrottleTests(AuthApiTestCase):
    def test_login_attempts_are_rate_limited(self):
        url = "/api/v1/auth/login/"
        payload = {"username": "throttle-user", "password": "wrong-password"}

        for _ in range(3):
            response = self.post_json(url, payload)
            self.assertEqual(response.status_code, 401)

        throttled = self.post_json(url, payload)
        self.assertEqual(throttled.status_code, 429)

    def test_register_attempts_are_rate_limited(self):
        url = "/api/v1/auth/register/"

        for index in range(3):
            response = self.post_json(
                url,
                {
                    "username": f"throttle-user-{index}",
                    "password": VALID_PASSWORD,
                },
            )
            self.assertEqual(response.status_code, 201)

        throttled = self.post_json(
            url,
            {"username": "throttle-user-3", "password": VALID_PASSWORD},
        )
        self.assertEqual(throttled.status_code, 429)