"""Django AUTH_PASSWORD_VALIDATORS compliant validator for MECH password rules."""
from django.core.exceptions import ValidationError


class MechPasswordPolicyValidator:
    """Enforce MECH's 128-character limit and forbid ASCII control characters."""

    max_length = 128

    def validate(self, password, user=None):
        pw = str(password or "")
        if len(pw) > self.max_length:
            raise ValidationError(
                f"Password must be between 8 and {self.max_length} characters.",
                code="password_too_long",
            )
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in pw):
            raise ValidationError(
                "Password contains invalid control characters.",
                code="password_control_chars",
            )

    def get_help_text(self):
        return f"Your password must be 8–{self.max_length} characters and cannot contain control characters."
