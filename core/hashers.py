"""Custom Django password hasher supporting MECH's legacy scrypt$ hashes."""
import hashlib
import secrets

from django.contrib.auth.hashers import BasePasswordHasher, mask_hash
from django.utils.crypto import constant_time_compare
from django.utils.translation import gettext_noop as _


class MechScryptPasswordHasher(BasePasswordHasher):
    """Verify and encode legacy `scrypt$<salt>$<hex_digest>` password hashes."""

    algorithm = "scrypt"
    library = ("hashlib", "hashlib")
    n = 16384
    r = 8
    p = 1
    dklen = 32

    def salt(self):
        return secrets.token_hex(16)

    def _derive_hex(self, password, salt):
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt.encode("utf-8"),
            n=self.n,
            r=self.r,
            p=self.p,
            dklen=self.dklen,
        )
        return dk.hex()

    def encode(self, password, salt):
        self._check_encode_args(password, salt)
        return f"{self.algorithm}${salt}${self._derive_hex(password, salt)}"

    def decode(self, encoded):
        parts = str(encoded or "").split("$")
        if len(parts) != 3 or parts[0] != self.algorithm or not parts[1] or not parts[2]:
            raise ValueError("Invalid scrypt password hash format.")
        return {
            "algorithm": parts[0],
            "salt": parts[1],
            "hash": parts[2],
        }

    def verify(self, password, encoded):
        if password is None or not encoded:
            return False
        try:
            decoded = self.decode(encoded)
        except ValueError:
            return False
        return constant_time_compare(self._derive_hex(password, decoded["salt"]), decoded["hash"])

    def safe_summary(self, encoded):
        decoded = self.decode(encoded)
        return {
            _("algorithm"): decoded["algorithm"],
            _("work factor"): f"n={self.n}, r={self.r}, p={self.p}",
            _("salt"): mask_hash(decoded["salt"]),
            _("hash"): mask_hash(decoded["hash"]),
        }

    def harden_runtime(self, password, encoded):
        pass
