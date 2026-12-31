"""Read-only conversion for the initial local account. Django upgrades it on login."""
from django.contrib.auth.hashers import BasePasswordHasher
from django.utils.crypto import constant_time_compare
from hashlib import scrypt


class PreviousHasher(BasePasswordHasher):
    algorithm = "previous"

    def verify(self, password, encoded):
        _, salt, verifier = encoded.split("$")
        return constant_time_compare(scrypt(password.encode(), salt=bytes.fromhex(salt),
            n=32768, r=8, p=3, maxmem=67108864).hex(), verifier)

    def must_update(self, encoded):
        return True
