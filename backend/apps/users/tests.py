import uuid

from django.test import TestCase

from apps.users.models import User


class UserModelTests(TestCase):
    def test_primary_key_is_uuid(self):
        user = User(username="demo")

        self.assertIsInstance(user.pk, uuid.UUID)
