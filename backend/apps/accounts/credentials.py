from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def _fernet():
    key = settings.MT5_CREDENTIAL_ENCRYPTION_KEY
    if not key:
        raise ImproperlyConfigured(
            "MT5_CREDENTIAL_ENCRYPTION_KEY must be configured."
        )
    try:
        return Fernet(key.encode("ascii"))
    except (TypeError, ValueError, UnicodeEncodeError) as error:
        raise ImproperlyConfigured(
            "MT5_CREDENTIAL_ENCRYPTION_KEY must be a valid Fernet key."
        ) from error


def encrypt_password(password):
    if not password:
        raise ValueError("A non-empty broker password is required.")
    return _fernet().encrypt(password.encode("utf-8")).decode("ascii")


def decrypt_password(encrypted_password):
    try:
        return _fernet().decrypt(encrypted_password.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeDecodeError, ValueError) as error:
        raise ImproperlyConfigured(
            "Broker credentials cannot be decrypted with the configured key."
        ) from error
