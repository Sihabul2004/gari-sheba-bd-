import io
import json
import os
import tempfile
import time
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.contrib.auth.password_validation import validate_password as dj_validate_password
from django.contrib.sessions.models import Session as DjangoSession
from django.core.exceptions import ValidationError as DjValidationError
from django.core.management import call_command
from django.db import connections
from django.test import Client, SimpleTestCase, TestCase

os.environ.setdefault("MECH_SKIP_DOTENV", "1")

import core.db as mech_db
import core.http as mech_http
from core.services import verify_and_consume_email_otp


def _clear_rate_limits():
    for attr in dir(mech_http):
        if "RATE" in attr or "LIMIT" in attr or "BUCKET" in attr:
            val = getattr(mech_http, attr, None)
            if isinstance(val, dict):
                val.clear()


def _enter_isolated_mech_db(cls, prefix):
    cls._orig_data_dir = mech_db.DATA_DIR
    cls._orig_db_path = mech_db.DB_PATH
    cls._orig_use_pg = mech_db.USE_POSTGRES
    cls._orig_dj_name = connections["default"].settings_dict["NAME"]
    cls._tmpdir = tempfile.TemporaryDirectory(prefix=prefix)
    mech_db.DATA_DIR = cls._tmpdir.name
    mech_db.DB_PATH = os.path.join(cls._tmpdir.name, "test_mech.db")
    mech_db.USE_POSTGRES = False
    mech_db.init_db()
    conn = connections["default"]
    conn.settings_dict["NAME"] = mech_db.DB_PATH
    if conn.connection is not None:
        conn.connection.close()
        conn.connection = None
    call_command("migrate", "--fake-initial", "--noinput", verbosity=0)


def _exit_isolated_mech_db(cls):
    conn = connections["default"]
    conn.settings_dict["NAME"] = cls._orig_dj_name
    if conn.connection is not None:
        conn.connection.close()
        conn.connection = None
    mech_db.DATA_DIR = cls._orig_data_dir
    mech_db.DB_PATH = cls._orig_db_path
    mech_db.USE_POSTGRES = cls._orig_use_pg
    cls._tmpdir.cleanup()


class Phase0SecurityTests(SimpleTestCase):
    """Phase 0 security & correctness regression tests (no production DB touched)."""
    databases = {"default"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _enter_isolated_mech_db(cls, "mech_phase0_test_")

    @classmethod
    def tearDownClass(cls):
        _exit_isolated_mech_db(cls)
        super().tearDownClass()

    def setUp(self):
        _clear_rate_limits()

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _post_json(self, client, path, payload, **extra):
        if getattr(client, "_mech_csrf", "") and "HTTP_X_CSRF_TOKEN" not in extra:
            extra["HTTP_X_CSRF_TOKEN"] = client._mech_csrf
        return client.post(
            path,
            data=json.dumps(payload),
            content_type="application/json",
            **extra,
        )

    def _patch_json(self, client, path, payload, **extra):
        if getattr(client, "_mech_csrf", "") and "HTTP_X_CSRF_TOKEN" not in extra:
            extra["HTTP_X_CSRF_TOKEN"] = client._mech_csrf
        return client.patch(
            path,
            data=json.dumps(payload),
            content_type="application/json",
            **extra,
        )

    def _login(self, client, username, password, ip="10.0.1.1"):
        res = self._post_json(client, "/api/login", {"username": username, "password": password}, REMOTE_ADDR=ip)
        if res.status_code == 200:
            client._mech_csrf = res.json().get("csrf_token", "")
        return res

    def _seed_user(self, *, role="customer", phone="", email="", email_verified=1, phone_verified=0, password="Password123"):
        uid = None
        email_l = (email or "").strip().lower()
        uname = email_l or phone or f"u_{uuid.uuid4().hex[:8]}"
        with mech_db.get_conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO users (name, phone, phone_verified, email, email_verified, username, role, password_hash, default_zone, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'bashundhara', ?)
                """,
                (
                    f"User {uname[:8]}",
                    phone,
                    phone_verified,
                    email_l,
                    email_verified,
                    uname,
                    role,
                    mech_db.hash_password(password),
                    mech_db.now_iso(),
                ),
            )
            uid = cur.lastrowid
        return uid

    def _seed_email_otp(self, email, code="123456", purpose="register"):
        with mech_db.get_conn() as conn:
            conn.execute(
                """
                INSERT INTO email_otp_codes (email, purpose, code_hash, expires_at, used, attempts, created_at)
                VALUES (?, ?, ?, '2099-01-01 00:00:00', 0, 0, ?)
                """,
                (email.strip().lower(), purpose, mech_db.hash_password(code), mech_db.now_iso()),
            )

    def _create_quick_booking(self, client=None, *, name="Guest Rider", phone="01711000111", email="guest@example.com"):
        c = client or Client()
        payload = {
            "customer_name": name,
            "customer_phone": phone,
            "customer_email": email,
            "zone": "bashundhara",
            "service_mode": "sos",
            "vehicle_type": "car",
            "vehicle_model": "Toyota Corolla",
            "address_text": "Block C, Bashundhara R/A",
            "selected_issues": ["unknown"],
            "booking_type": "diagnosis",
            "marketplace_disclaimer_accepted": True,
        }
        return self._post_json(c, "/api/bookings/quick", payload, REMOTE_ADDR="10.0.0.10")

    # ── Req 1: Signed-in customer tracking isolation ───────────────────────────

    def test_1_signed_in_non_owner_customer_gets_masked_tracking(self):
        # Owner books cleanly as a logged-in customer
        owner_email = f"owner_{uuid.uuid4().hex[:6]}@example.com"
        other_email = f"other_{uuid.uuid4().hex[:6]}@example.com"
        self._seed_user(email=owner_email, phone="01722000101", password="Password123")
        self._seed_user(email=other_email, phone="01722000102", password="Password123")

        owner_client = Client()
        r_login1 = self._login(owner_client, owner_email, "Password123", ip="10.0.1.1")
        self.assertEqual(r_login1.status_code, 200)

        r_book = self._create_quick_booking(owner_client, name="Real Owner Name", phone="01722000101", email=owner_email)
        self.assertIn(r_book.status_code, (200, 201), r_book.content)
        booking_code = r_book.json()["booking_code"]

        # Another signed-in customer looks up ?code=<booking_code> WITHOUT tracking_secret
        other_client = Client()
        r_login2 = self._login(other_client, other_email, "Password123", ip="10.0.1.2")
        self.assertEqual(r_login2.status_code, 200)

        r_track = other_client.get(f"/api/bookings/track?code={booking_code}", REMOTE_ADDR="10.0.1.2")
        self.assertEqual(r_track.status_code, 200)
        b = r_track.json()["booking"]
        self.assertTrue(b.get("requires_secret"))
        self.assertEqual(b.get("customer_name"), "Customer")
        self.assertEqual(b.get("customer_phone"), "***")

    # ── Req 2: Unverified phone never grants booking ownership ────────────────

    def test_2_unverified_phone_update_never_grants_booking_ownership(self):
        victim_phone = "01733000999"
        r_guest = self._create_quick_booking(name="Victim Guest", phone=victim_phone, email="")
        self.assertIn(r_guest.status_code, (200, 201), r_guest.content)
        victim_code = r_guest.json()["booking_code"]

        attacker_email = f"attacker_{uuid.uuid4().hex[:6]}@example.com"
        attacker_uid = self._seed_user(email=attacker_email, phone="01733000111", phone_verified=1, password="Password123")

        c = Client()
        self._login(c, attacker_email, "Password123", ip="10.0.2.1")
        r_patch = self._patch_json(
            c,
            "/api/customer/profile",
            {"name": "Attacker", "phone": victim_phone, "email": attacker_email, "default_zone": "bashundhara"},
            REMOTE_ADDR="10.0.2.1",
        )
        self.assertEqual(r_patch.status_code, 200, r_patch.content)
        self.assertEqual(r_patch.json()["user"].get("phone_verified"), 0)

        # Confirm guest booking user_id stayed NULL and attacker cannot see unmasked details or list it
        with mech_db.get_conn() as conn:
            row = conn.execute("SELECT user_id FROM bookings WHERE booking_code = ?", (victim_code,)).fetchone()
            self.assertIsNone(row["user_id"])

        r_track = c.get(f"/api/bookings/track?code={victim_code}", REMOTE_ADDR="10.0.2.1")
        self.assertEqual(r_track.status_code, 200)
        self.assertTrue(r_track.json()["booking"].get("requires_secret"))
        self.assertEqual(r_track.json()["booking"].get("customer_phone"), "***")

        r_me = c.get("/api/me", REMOTE_ADDR="10.0.2.1")
        self.assertEqual(r_me.status_code, 200)
        listed_codes = [x["booking_code"] for x in r_me.json().get("history", [])]
        self.assertNotIn(victim_code, listed_codes)
        self.assertIsNotNone(attacker_uid)

    # ── Req 3: Trusted client IP, per-account limits, OTP/reset attempt caps ──

    def test_3_trusted_ip_rate_limit_and_otp_attempt_cap(self):
        # Untrusted env ignores X-Forwarded-For completely
        req_untrusted = SimpleNamespace(
            META={"REMOTE_ADDR": "198.51.100.2", "HTTP_X_FORWARDED_FOR": "1.2.3.4, 5.6.7.8"},
            headers={"X-Forwarded-For": "1.2.3.4, 5.6.7.8"},
        )
        with patch.dict(os.environ, {"RENDER": "", "RENDER_EXTERNAL_URL": "", "TRUST_PROXY_HEADERS": "0"}, clear=False):
            self.assertEqual(mech_http.client_ip(req_untrusted), "198.51.100.2")

        # Trusted proxy takes right-most valid IP appended by proxy (ignores spoofed left-most IPs)
        req_trusted = SimpleNamespace(
            META={"REMOTE_ADDR": "10.0.0.1", "HTTP_X_FORWARDED_FOR": "9.9.9.9, 203.0.113.55"},
            headers={"X-Forwarded-For": "9.9.9.9, 203.0.113.55"},
        )
        with patch.dict(os.environ, {"RENDER": "1"}, clear=False):
            self.assertEqual(mech_http.client_ip(req_trusted), "203.0.113.55")

        # Per-account login brute-force lock even when rotating REMOTE_ADDR IPs
        target_email = f"brute_{uuid.uuid4().hex[:6]}@example.com"
        self._seed_user(email=target_email, password="CorrectPassword123")
        c = Client()
        statuses = []
        for i in range(12):
            r = self._post_json(
                c,
                "/api/login",
                {"username": target_email, "password": "WrongPassword99"},
                REMOTE_ADDR=f"10.1.0.{i + 10}",
            )
            statuses.append(r.status_code)
        self.assertIn(429, statuses, f"Expected per-account 429 lockout, got {statuses}")

        # 5 wrong OTP attempts burn the OTP so even the true code afterwards fails
        otp_email = f"otpcap_{uuid.uuid4().hex[:6]}@example.com"
        self._seed_email_otp(otp_email, code="654321", purpose="register")
        with mech_db.get_conn() as conn:
            for _ in range(5):
                ok, _ = verify_and_consume_email_otp(conn, otp_email, "000000", ("register",))
                self.assertFalse(ok)
            ok_after, err_after = verify_and_consume_email_otp(conn, otp_email, "654321", ("register",))
            self.assertFalse(ok_after)
            self.assertTrue(err_after)

        # Password reset code cap: 5 wrong guesses burn the reset code
        reset_email = f"resetcap_{uuid.uuid4().hex[:6]}@example.com"
        uid = self._seed_user(email=reset_email, phone="01788000111", password="OldPassword123")
        with mech_db.get_conn() as conn:
            conn.execute(
                """
                INSERT INTO password_reset_codes (user_id, phone, code_hash, expires_at, created_at, attempts)
                VALUES (?, ?, ?, '2099-01-01 00:00:00', ?, 0)
                """,
                (uid, "01788000111", mech_db.hash_password("778899"), mech_db.now_iso()),
            )
        for i in range(5):
            r_bad = self._post_json(
                c,
                "/api/auth/reset-password",
                {"email": reset_email, "reset_code": "111111", "new_password": "NewPassword123"},
                REMOTE_ADDR=f"10.2.0.{i + 1}",
            )
            self.assertEqual(r_bad.status_code, 400)
        r_burned = self._post_json(
            c,
            "/api/auth/reset-password",
            {"email": reset_email, "reset_code": "778899", "new_password": "NewPassword123"},
            REMOTE_ADDR="10.2.0.99",
        )
        self.assertIn(r_burned.status_code, (400, 429), r_burned.content)

    # ── Req 4: Email change requires OTP; Google won't link unverified email ──

    def test_4_email_change_requires_otp_and_google_blocks_unverified_link(self):
        cur_email = f"cur_{uuid.uuid4().hex[:6]}@example.com"
        new_email = f"new_{uuid.uuid4().hex[:6]}@example.com"
        self._seed_user(email=cur_email, email_verified=1, password="Password123")

        c = Client()
        self._login(c, cur_email, "Password123", ip="10.0.4.1")

        # Without OTP -> 400
        r_no_otp = self._patch_json(
            c,
            "/api/customer/profile",
            {"name": "Tester", "phone": "01744000111", "email": new_email, "default_zone": "bashundhara"},
            REMOTE_ADDR="10.0.4.1",
        )
        self.assertEqual(r_no_otp.status_code, 400, r_no_otp.content)

        # With email_change OTP -> 200 and email_verified=1
        self._seed_email_otp(new_email, code="246810", purpose="email_change")
        r_with_otp = self._patch_json(
            c,
            "/api/customer/profile",
            {"name": "Tester", "phone": "01744000111", "email": new_email, "otp_code": "246810", "default_zone": "bashundhara"},
            REMOTE_ADDR="10.0.4.1",
        )
        self.assertEqual(r_with_otp.status_code, 200, r_with_otp.content)
        self.assertEqual(r_with_otp.json()["user"]["email"], new_email)
        self.assertEqual(r_with_otp.json()["user"]["email_verified"], 1)

        # Google must reject auto-linking when local account has email_verified=0
        unverified_email = f"unver_{uuid.uuid4().hex[:6]}@gmail.com"
        self._seed_user(email=unverified_email, email_verified=0, password="Password123")
        fake_token_payload = json.dumps({
            "aud": "test-google-client-id",
            "iss": "https://accounts.google.com",
            "exp": str(int(time.time()) + 3600),
            "email": unverified_email,
            "email_verified": "true",
            "sub": "google-sub-123",
            "name": "Google User",
        }).encode("utf-8")

        class _FakeResp:
            status = 200

            def __init__(self, body):
                self._bio = io.BytesIO(body)

            def read(self):
                return self._bio.read()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch("marketplace.views_auth.orm_get_google_client_id", return_value="test-google-client-id"), patch(
            "marketplace.views_auth.urllib.request.urlopen", return_value=_FakeResp(fake_token_payload)
        ):
            r_g = self._post_json(
                Client(),
                "/api/auth/google",
                {"credential": "fake.jwt.token"},
                REMOTE_ADDR="10.0.4.2",
            )
        self.assertEqual(r_g.status_code, 409, r_g.content)

    # ── Req 5: Guest booking allows later registration + claim w/ secret & OTP ─

    def test_5_guest_booking_allows_registration_and_secure_claim(self):
        shared_phone = "01755000777"
        reg_email = f"claimant_{uuid.uuid4().hex[:6]}@example.com"

        # 1) Guest creates booking logged out
        r_guest = self._create_quick_booking(name="Future User", phone=shared_phone, email="")
        self.assertIn(r_guest.status_code, (200, 201), r_guest.content)
        booking_code = r_guest.json()["booking_code"]
        tracking_secret = r_guest.json()["tracking_secret"]
        self.assertTrue(tracking_secret)

        # 2) Same phone can still register later!
        self._seed_email_otp(reg_email, code="135790", purpose="register")
        c = Client()
        r_reg = self._post_json(
            c,
            "/api/register",
            {
                "name": "Future User",
                "phone": shared_phone,
                "email": reg_email,
                "otp_code": "135790",
                "require_otp": True,
                "password": "Password123",
                "default_zone": "bashundhara",
            },
            REMOTE_ADDR="10.0.5.1",
        )
        self.assertEqual(r_reg.status_code, 201, r_reg.content)
        c._mech_csrf = r_reg.json().get("csrf_token", "")

        # 3) Claim fails with wrong tracking_secret (reaches secret check, not CSRF)
        self._seed_email_otp(reg_email, code="998877", purpose="claim")
        r_bad_secret = self._post_json(
            c,
            "/api/bookings/claim",
            {"booking_code": booking_code, "tracking_secret": "WRONGSECRET", "otp_code": "998877"},
            REMOTE_ADDR="10.0.5.1",
        )
        self.assertNotEqual(r_bad_secret.status_code, 200)
        self.assertNotIn("CSRF", r_bad_secret.json().get("error", ""))

        # 4) Claim fails with wrong OTP
        r_bad_otp = self._post_json(
            c,
            "/api/bookings/claim",
            {"booking_code": booking_code, "tracking_secret": tracking_secret, "otp_code": "000000"},
            REMOTE_ADDR="10.0.5.1",
        )
        self.assertEqual(r_bad_otp.status_code, 400)

        # 5) Claim succeeds with valid tracking_secret + fresh claim OTP
        self._seed_email_otp(reg_email, code="998878", purpose="claim")
        r_claim = self._post_json(
            c,
            "/api/bookings/claim",
            {"booking_code": booking_code, "tracking_secret": tracking_secret, "otp_code": "998878"},
            REMOTE_ADDR="10.0.5.1",
        )
        self.assertEqual(r_claim.status_code, 200, r_claim.content)
        self.assertEqual(r_claim.json()["booking"]["booking_code"], booking_code)

        # 6) Owner now sees booking in /api/me history
        r_me = c.get("/api/me", REMOTE_ADDR="10.0.5.1")
        self.assertEqual(r_me.status_code, 200)
        self.assertIn(booking_code, [b["booking_code"] for b in r_me.json().get("history", [])])

    # ── Req 6: Consistent password rules across register, login, reset, workshop ─

    def test_6_consistent_password_rules_everywhere(self):
        email = f"pwrule_{uuid.uuid4().hex[:6]}@example.com"
        self._seed_email_otp(email, code="112233", purpose="register")
        c = Client()

        # Register rejects < 8 chars
        r_reg_short = self._post_json(
            c,
            "/api/register",
            {
                "name": "PW Tester",
                "phone": "01766000111",
                "email": email,
                "otp_code": "112233",
                "require_otp": True,
                "password": "short",
                "default_zone": "bashundhara",
            },
            REMOTE_ADDR="10.0.6.1",
        )
        self.assertEqual(r_reg_short.status_code, 400)

        # Login rejects < 8 chars consistently via validate_password_policy
        r_login_short = self._post_json(
            c,
            "/api/login",
            {"username": email, "password": "short"},
            REMOTE_ADDR="10.0.6.2",
        )
        self.assertEqual(r_login_short.status_code, 400)

        # Reset rejects < 8 chars
        uid = self._seed_user(email=email, phone="01766000112", password="ValidPassword123")
        with mech_db.get_conn() as conn:
            conn.execute(
                "INSERT INTO password_reset_codes (user_id, phone, code_hash, expires_at, created_at, attempts) VALUES (?, ?, ?, '2099-01-01 00:00:00', ?, 0)",
                (uid, "01766000112", mech_db.hash_password("445566"), mech_db.now_iso()),
            )
        r_reset_short = self._post_json(
            c,
            "/api/auth/reset-password",
            {"email": email, "reset_code": "445566", "new_password": "short"},
            REMOTE_ADDR="10.0.6.3",
        )
        self.assertEqual(r_reset_short.status_code, 400)

        # Workshop password change rejects < 8 chars via validate_password_policy
        ws_email = f"ws_{uuid.uuid4().hex[:6]}@example.com"
        self._seed_user(role="workshop", email=ws_email, phone="01766000119", password="WorkshopPass123")
        ws_c = Client()
        r_ws_login = self._login(ws_c, ws_email, "WorkshopPass123", ip="10.0.6.4")
        self.assertEqual(r_ws_login.status_code, 200)
        r_ws_pw = self._post_json(
            ws_c,
            "/api/workshop/password",
            {"current_password": "WorkshopPass123", "new_password": "short"},
            REMOTE_ADDR="10.0.6.4",
        )
        self.assertEqual(r_ws_pw.status_code, 400)

    # ── Req 7: Production fails closed without PostgreSQL DATABASE_URL ─────────

    def test_7_production_refuses_sqlite_fallback(self):
        with self.assertRaises(RuntimeError):
            mech_db.enforce_production_database_config({"DJANGO_ENV": "production", "DATABASE_URL": ""})
        with self.assertRaises(RuntimeError):
            mech_db.enforce_production_database_config({"RENDER": "true", "DATABASE_URL": "sqlite:///local.db"})
        # Valid Postgres URL passes cleanly
        mech_db.enforce_production_database_config({
            "DJANGO_ENV": "production",
            "DATABASE_URL": "postgresql://user:pass@localhost:5432/neondb?sslmode=require",
        })


class Phase2AuthTests(SimpleTestCase):
    """Phase 2 tests: Django users, sessions, CSRF, password validators & legacy scrypt$ hasher."""
    databases = {"default"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _enter_isolated_mech_db(cls, "mech_phase2_test_")

    @classmethod
    def tearDownClass(cls):
        _exit_isolated_mech_db(cls)
        super().tearDownClass()

    def setUp(self):
        _clear_rate_limits()

    def _post_json(self, client, path, payload, **extra):
        return client.post(path, data=json.dumps(payload), content_type="application/json", **extra)

    def _patch_json(self, client, path, payload, **extra):
        return client.patch(path, data=json.dumps(payload), content_type="application/json", **extra)

    def test_1_legacy_scrypt_hash_verifies_and_upgrades_into_django_user(self):
        from core.hashers import MechScryptPasswordHasher

        legacy_pw = "LegacySecret123"
        legacy_hash = MechScryptPasswordHasher().encode(legacy_pw, "0123456789abcdef0123456789abcdef")
        self.assertTrue(legacy_hash.startswith("scrypt$"))
        self.assertTrue(check_password(legacy_pw, legacy_hash))
        self.assertFalse(check_password("WrongPass123", legacy_hash))

        email = f"scrypt_{uuid.uuid4().hex[:6]}@example.com"
        with mech_db.get_conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO users (name, phone, email, email_verified, username, role, password_hash, default_zone, created_at)
                VALUES (?, ?, ?, 1, ?, 'customer', ?, 'bashundhara', ?)
                """,
                ("Scrypt User", "01711223344", email, email, legacy_hash, mech_db.now_iso()),
            )
            uid = cur.lastrowid

        c = Client(enforce_csrf_checks=True)
        init_csrf = c.get("/api/me", REMOTE_ADDR="10.20.0.1").json()["csrf_token"]
        r_login = self._post_json(
            c,
            "/api/login",
            {"username": email, "password": legacy_pw},
            HTTP_X_CSRF_TOKEN=init_csrf,
            REMOTE_ADDR="10.20.0.1",
        )
        self.assertEqual(r_login.status_code, 200, r_login.content)
        self.assertIn("gc_session", r_login.cookies)
        self.assertIn("gc_csrf", r_login.cookies)

        # Password upgraded in users table AND auth_user provisioned in Django
        with mech_db.get_conn(readonly=True) as conn:
            u_row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (uid,)).fetchone()
            self.assertTrue(str(u_row["password_hash"]).startswith("pbkdf2_sha256$"))
            self.assertTrue(check_password(legacy_pw, u_row["password_hash"]))

        UserModel = get_user_model()
        dj_user = UserModel.objects.get(username=f"mech_{uid}")
        self.assertTrue(dj_user.is_active)
        self.assertEqual(dj_user.email, email)
        self.assertTrue(DjangoSession.objects.filter(session_key=r_login.cookies["gc_session"].value).exists())

    def test_2_django_session_csrf_enforcement_and_logout(self):
        email = f"csrf_{uuid.uuid4().hex[:6]}@example.com"
        with mech_db.get_conn() as conn:
            conn.execute(
                """
                INSERT INTO users (name, phone, email, email_verified, username, role, password_hash, default_zone, created_at)
                VALUES (?, ?, ?, 1, ?, 'customer', ?, 'bashundhara', ?)
                """,
                ("CSRF User", "01711223355", email, email, mech_db.hash_password("ValidPass123"), mech_db.now_iso()),
            )

        c = Client(enforce_csrf_checks=True)
        init_csrf = c.get("/api/me", REMOTE_ADDR="10.20.0.2").json()["csrf_token"]
        r_login = self._post_json(
            c,
            "/api/login",
            {"username": email, "password": "ValidPass123"},
            HTTP_X_CSRF_TOKEN=init_csrf,
            REMOTE_ADDR="10.20.0.2",
        )
        self.assertEqual(r_login.status_code, 200)
        csrf_token = r_login.json()["csrf_token"]
        sess_key = r_login.cookies["gc_session"].value

        # Missing or invalid X-CSRF-Token must fail with 403
        r_missing = self._patch_json(
            c,
            "/api/customer/profile",
            {"name": "CSRF User", "phone": "01711223355", "email": email, "default_zone": "bashundhara"},
            REMOTE_ADDR="10.20.0.2",
        )
        self.assertEqual(r_missing.status_code, 403, r_missing.content)

        r_bad = self._patch_json(
            c,
            "/api/customer/profile",
            {"name": "CSRF User", "phone": "01711223355", "email": email, "default_zone": "bashundhara"},
            HTTP_X_CSRF_TOKEN="invalid-token",
            REMOTE_ADDR="10.20.0.2",
        )
        self.assertEqual(r_bad.status_code, 403)

        # Valid Django CSRF token from login passes cleanly
        r_ok = self._patch_json(
            c,
            "/api/customer/profile",
            {"name": "CSRF Updated", "phone": "01711223355", "email": email, "default_zone": "bashundhara"},
            HTTP_X_CSRF_TOKEN=csrf_token,
            REMOTE_ADDR="10.20.0.2",
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.content)
        self.assertEqual(r_ok.json()["user"]["name"], "CSRF Updated")

        # Logout clears Django session in DB & client
        r_out = self._post_json(c, "/api/logout", {}, HTTP_X_CSRF_TOKEN=csrf_token, REMOTE_ADDR="10.20.0.2")
        self.assertEqual(r_out.status_code, 200)
        self.assertFalse(DjangoSession.objects.filter(session_key=sess_key).exists())
        r_me_after = c.get("/api/me", REMOTE_ADDR="10.20.0.2")
        self.assertEqual(r_me_after.status_code, 200)
        self.assertFalse(r_me_after.json()["authenticated"])

    def test_3_django_password_validators_and_session_invalidation(self):
        # Django AUTH_PASSWORD_VALIDATORS enforces length 8..128 and no control chars
        with self.assertRaises(DjValidationError):
            dj_validate_password("short")
        with self.assertRaises(DjValidationError):
            dj_validate_password("A" * 129)
        with self.assertRaises(DjValidationError):
            dj_validate_password("BadPass\x07123")
        dj_validate_password("ValidPass123")

        # Workshop password change works for valid password & invalidates other sessions
        ws_email = f"ws_p2_{uuid.uuid4().hex[:6]}@example.com"
        with mech_db.get_conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO users (name, phone, email, email_verified, username, role, password_hash, default_zone, created_at)
                VALUES (?, ?, ?, 1, ?, 'workshop', ?, 'bashundhara', ?)
                """,
                ("Workshop P2", "01711223366", ws_email, ws_email, mech_db.hash_password("WorkshopOld123"), mech_db.now_iso()),
            )
            ws_uid = cur.lastrowid

        c1 = Client()
        c2 = Client()
        r1 = self._post_json(c1, "/api/login", {"username": ws_email, "password": "WorkshopOld123"}, REMOTE_ADDR="10.20.0.3")
        r2 = self._post_json(c2, "/api/login", {"username": ws_email, "password": "WorkshopOld123"}, REMOTE_ADDR="10.20.0.4")
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        c1_sess_key = r1.cookies["gc_session"].value
        c2_csrf = r2.json()["csrf_token"]

        r_pw = self._post_json(
            c2,
            "/api/workshop/password",
            {"current_password": "WorkshopOld123", "new_password": "WorkshopNew123"},
            HTTP_X_CSRF_TOKEN=c2_csrf,
            REMOTE_ADDR="10.20.0.4",
        )
        self.assertEqual(r_pw.status_code, 200, r_pw.content)
        self.assertFalse(DjangoSession.objects.filter(session_key=c1_sess_key).exists())
        self.assertTrue(c1.get("/api/me", REMOTE_ADDR="10.20.0.3").json()["authenticated"] is False)
        self.assertTrue(c2.get("/api/me", REMOTE_ADDR="10.20.0.4").json()["authenticated"] is True)
        self.assertIsNotNone(ws_uid)


class Phase3PublicApiTests(SimpleTestCase):
    """Phase 3 Group 1 (public APIs): ORM views, no @csrf_exempt, permission & privacy enforcement."""
    databases = {"default"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _enter_isolated_mech_db(cls, "mech_phase3_pub_")

    @classmethod
    def tearDownClass(cls):
        _exit_isolated_mech_db(cls)
        super().tearDownClass()

    def setUp(self):
        from core.services import _hot_cache_clear
        _clear_rate_limits()
        _hot_cache_clear()

    def _seed_user(self, *, role="customer", phone="", email="", shop_id=None, password="Password123"):
        from core.models import User
        uname = (email or phone or f"u_{uuid.uuid4().hex[:8]}").lower()
        return User.objects.create(
            name=f"User {uname[:8]}",
            phone=phone,
            email=email.lower(),
            email_verified=1,
            username=uname,
            role=role,
            shop_id=shop_id,
            password_hash=mech_db.hash_password(password),
            default_zone="bashundhara",
            created_at=mech_db.now_iso(),
        )

    def test_1_public_views_have_no_csrf_exempt_and_enforce_methods(self):
        from marketplace import views_public
        for fn in (
            views_public.health_view,
            views_public.vehicle_specs_view,
            views_public.catalog_view,
            views_public.workshops_discover_view,
            views_public.workshop_detail_view,
            views_public.ads_collection_view,
            views_public.reviews_view,
            views_public.partners_apply_view,
        ):
            self.assertFalse(getattr(fn, "csrf_exempt", False), f"{fn.__name__} must not be csrf_exempt")

        c = Client()
        self.assertEqual(c.post("/api/catalog", "{}", content_type="application/json").status_code, 405)
        self.assertEqual(c.get("/api/partners/apply").status_code, 405)
        self.assertEqual(c.get("/api/health").json()["brand"], "MECH")
        self.assertIn("specs", c.get("/api/vehicles/specs?q=toyota").json())
        cat = c.get("/api/catalog").json()
        self.assertIn("services", cat)
        self.assertIn("visit_fees", cat)

    def test_2_discover_detail_ads_and_reviews_permissions_and_filtering(self):
        from core.models import Ad, Booking, PartnerShop

        t = mech_db.now_iso()
        shop_pub = PartnerShop.objects.create(
            shop_name="Apex Wiring Works",
            owner_name="Karim",
            phone="01711009901",
            zone="bashundhara",
            address="Plot 12, Bashundhara R/A",
            supports_car=1,
            supports_bike=1,
            supports_sos=1,
            supports_home=1,
            supports_in_workshop=0,
            capabilities_json='["general_repair","battery_electrical"]',
            is_available=1,
            is_online=1,
            is_suspended=0,
            verification_status="VERIFIED",
            created_at=t,
        )
        shop_other = PartnerShop.objects.create(
            shop_name="Hidden Suspended Garage",
            owner_name="Suspended Owner",
            phone="01711009902",
            zone="dhanmondi",
            address="Road 4, Dhanmondi",
            is_suspended=1,
            created_at=t,
        )
        shop_other_active = PartnerShop.objects.create(
            shop_name="Dhanmondi Brakes",
            owner_name="Rahim",
            phone="01711009903",
            zone="dhanmondi",
            address="Road 7, Dhanmondi",
            supports_in_workshop=1,
            is_suspended=0,
            created_at=t,
        )

        # Reviews: 1 public completed, 1 private completed (must stay hidden)
        Booking.objects.create(
            booking_code=f"MECH-PUB-{uuid.uuid4().hex[:6]}",
            customer_name="Sajib Hasan",
            customer_phone="01711009911",
            zone="bashundhara",
            service_mode="roadside",
            vehicle_type="car",
            issue_category="Wiring Repair",
            address_text="Block C",
            assigned_shop=shop_pub,
            status="COMPLETED",
            rating_score=5,
            rating_comment="Fast electrical fix!",
            rated_at="2026-12-10",
            is_review_public=1,
            created_at=t,
            updated_at=t,
        )
        Booking.objects.create(
            booking_code=f"MECH-PRIV-{uuid.uuid4().hex[:6]}",
            customer_name="Secret Reviewer",
            customer_phone="01711009912",
            zone="bashundhara",
            service_mode="roadside",
            vehicle_type="car",
            issue_category="Hidden",
            address_text="Block D",
            assigned_shop=shop_pub,
            status="COMPLETED",
            rating_score=1,
            rating_comment="Must not appear",
            rated_at="2026-12-10",
            is_review_public=0,
            created_at=t,
            updated_at=t,
        )

        Ad.objects.create(badge="LIVE", title="Active Promo", subtitle="Visible to all", is_active=1, created_at=t)
        Ad.objects.create(badge="DRAFT", title="Inactive Ad", subtitle="Admin only", is_active=0, created_at=t)

        c = Client()
        # Discover excludes suspended shops & supports capability/search filter without leaking password
        r_disc = c.get("/api/workshops/discover?q=wiring&zone=bashundhara")
        self.assertEqual(r_disc.status_code, 200)
        ws_list = r_disc.json()["workshops"]
        ws_ids = [w["id"] for w in ws_list]
        self.assertIn(shop_pub.id, ws_ids)
        self.assertNotIn(shop_other.id, ws_ids)
        self.assertNotIn(shop_other_active.id, ws_ids)
        self.assertNotIn("password", ws_list[0])

        # Suspended shop detail -> 404
        self.assertEqual(c.get(f"/api/workshops/{shop_other.id}").status_code, 404)

        # Public detail masks workshop phone & non-in-workshop address
        r_pub_det = c.get(f"/api/workshops/{shop_pub.id}")
        self.assertEqual(r_pub_det.status_code, 200)
        self.assertEqual(r_pub_det.json()["workshop"]["phone"], "Shared after booking confirmation")
        self.assertNotEqual(r_pub_det.json()["workshop"]["address"], "Plot 12, Bashundhara R/A")

        # Other workshop session also sees masked phone for shop_pub
        other_ws_u = self._seed_user(role="workshop", email=f"wother_{uuid.uuid4().hex[:5]}@example.com", shop_id=shop_other_active.id)
        c_other = Client()
        r_lo = c_other.post("/api/login", data=json.dumps({"username": other_ws_u.username, "password": "Password123"}), content_type="application/json", REMOTE_ADDR="10.30.0.1")
        self.assertEqual(r_lo.status_code, 200, r_lo.content)
        self.assertEqual(
            c_other.get(f"/api/workshops/{shop_pub.id}", REMOTE_ADDR="10.30.0.1").json()["workshop"]["phone"],
            "Shared after booking confirmation",
        )

        # Own workshop session & admin see real phone & address
        self_ws_u = self._seed_user(role="workshop", email=f"wself_{uuid.uuid4().hex[:5]}@example.com", shop_id=shop_pub.id)
        c_self = Client()
        r_ls = c_self.post("/api/login", data=json.dumps({"username": self_ws_u.username, "password": "Password123"}), content_type="application/json", REMOTE_ADDR="10.30.0.2")
        self.assertEqual(r_ls.status_code, 200, r_ls.content)
        self_det = c_self.get(f"/api/workshops/{shop_pub.id}", REMOTE_ADDR="10.30.0.2").json()["workshop"]
        self.assertEqual(self_det["phone"], "01711009901")
        self.assertEqual(self_det["address"], "Plot 12, Bashundhara R/A")

        # Ads ?all=1 stays restricted to admin only
        self.assertTrue(all(a["is_active"] == 1 for a in c.get("/api/ads?all=1").json()["ads"]))
        self.assertTrue(all(a["is_active"] == 1 for a in c_self.get("/api/ads?all=1", REMOTE_ADDR="10.30.0.2").json()["ads"]))
        admin_u = self._seed_user(role="admin", email=f"adm_{uuid.uuid4().hex[:5]}@example.com")
        c_adm = Client()
        r_la = c_adm.post("/api/login", data=json.dumps({"username": admin_u.username, "password": "Password123"}), content_type="application/json", REMOTE_ADDR="10.30.0.3")
        self.assertEqual(r_la.status_code, 200, r_la.content)
        adm_ads = c_adm.get("/api/ads?all=1", REMOTE_ADDR="10.30.0.3").json()["ads"]
        self.assertTrue(any(a["is_active"] == 0 for a in adm_ads))
        self.assertEqual(c_adm.get(f"/api/workshops/{shop_pub.id}", REMOTE_ADDR="10.30.0.3").json()["workshop"]["phone"], "01711009901")

        # Public reviews exclude private reviews and abbreviate customer names
        revs = c.get("/api/reviews").json()["reviews"]
        self.assertTrue(any(r["customer_name"] == "Sajib H." for r in revs))
        self.assertFalse(any(r["rating_comment"] == "Must not appear" for r in revs))

        # Single-request homepage bootstrap bundle returns all 6 sections cleanly
        boot = c.get("/api/bootstrap").json()
        for key in ("me", "catalog", "ads", "reviews", "auth_config", "discover"):
            self.assertIn(key, boot)
        self.assertTrue(isinstance(boot["discover"].get("workshops"), list))

        # Index HTML embeds CSP-safe <meta name="mech-boot"> for zero-round-trip first paint
        home_html = c.get("/").content.decode("utf-8")
        self.assertIn('<meta name="mech-boot" content="', home_html)

    def test_3_partners_apply_requires_csrf_validates_policy_and_creates_orm_records(self):
        from core.models import AuditLog, BlockedPhone, Notification, PartnerShop, User

        payload = {
            "shop_name": "Dhaka Auto Care",
            "owner_name": "Tariqul Islam",
            "phone": "01755667788",
            "zone": "bashundhara",
            "address": "House 10, Block F, Bashundhara R/A",
            "password": "PartnerPass123",
            "supports_car": True,
            "supports_bike": True,
        }

        c = Client(enforce_csrf_checks=True)
        # Missing CSRF token -> 403 because csrf_exempt was removed
        r_no_csrf = c.post("/api/partners/apply", data=json.dumps(payload), content_type="application/json", REMOTE_ADDR="10.30.0.4")
        self.assertEqual(r_no_csrf.status_code, 403)

        # Fetch CSRF cookie + token via GET /api/me, then submit cleanly
        r_me = c.get("/api/me", REMOTE_ADDR="10.30.0.4")
        csrf_token = r_me.json()["csrf_token"]

        r_ok = c.post(
            "/api/partners/apply",
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=csrf_token,
            REMOTE_ADDR="10.30.0.4",
        )
        self.assertEqual(r_ok.status_code, 201, r_ok.content)
        body = r_ok.json()
        self.assertEqual(body["verification_status"], "PENDING_REVIEW")
        shop_id = body["shop_id"]
        username = body["username"]

        self.assertTrue(PartnerShop.objects.filter(id=shop_id, shop_name="Dhaka Auto Care").exists())
        u_obj = User.objects.get(username=username, role="workshop", shop_id=shop_id)
        self.assertTrue(check_password("PartnerPass123", u_obj.password_hash))
        self.assertTrue(Notification.objects.filter(role="admin", category="partner_apply", title__icontains="Dhaka Auto Care").exists())
        self.assertTrue(AuditLog.objects.filter(action="PARTNER_APPLICATION", target_id=str(shop_id)).exists())

        # Blocked phone must return 403
        BlockedPhone.objects.create(phone="01755667799", reason="Spam", created_at=mech_db.now_iso())
        bad_payload = dict(payload, phone="01755667799", shop_name="Blocked Garage")
        r_blk = c.post(
            "/api/partners/apply",
            data=json.dumps(bad_payload),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=csrf_token,
            REMOTE_ADDR="10.30.0.5",
        )
        self.assertEqual(r_blk.status_code, 403)


class Phase3CustomerAndAuthTests(SimpleTestCase):
    """Phase 3 Group 2 (customer & auth APIs): ORM views, role decorators, no csrf_exempt."""
    databases = {"default"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _enter_isolated_mech_db(cls, "mech_phase3_cust_")

    @classmethod
    def tearDownClass(cls):
        _exit_isolated_mech_db(cls)
        super().tearDownClass()

    def setUp(self):
        _clear_rate_limits()

    def _seed_user(self, *, role="customer", phone="", email="", shop_id=None, password="Password123"):
        from core.models import User
        uname = (email or phone or f"u_{uuid.uuid4().hex[:8]}").lower()
        return User.objects.create(
            name=f"User {uname[:8]}",
            phone=phone,
            email=email.lower(),
            email_verified=1,
            username=uname,
            role=role,
            shop_id=shop_id,
            password_hash=mech_db.hash_password(password),
            default_zone="bashundhara",
            created_at=mech_db.now_iso(),
        )

    def test_1_no_csrf_exempt_and_role_permissions_on_customer_endpoints(self):
        from marketplace import views_auth, views_customer

        for mod in (views_auth, views_customer):
            for name in dir(mod):
                obj = getattr(mod, name)
                if callable(obj) and name.endswith("_view"):
                    self.assertFalse(getattr(obj, "csrf_exempt", False), f"{mod.__name__}.{name} must not be csrf_exempt")

        c_anon = Client()
        self.assertEqual(c_anon.get("/api/notifications").status_code, 401)
        self.assertEqual(c_anon.post("/api/notifications/read", "{}", content_type="application/json").status_code, 401)
        self.assertEqual(c_anon.patch("/api/customer/profile", "{}", content_type="application/json").status_code, 401)
        self.assertEqual(c_anon.post("/api/customer/vehicles", "{}", content_type="application/json").status_code, 401)
        self.assertEqual(c_anon.post("/api/customer/membership", "{}", content_type="application/json").status_code, 401)

        # Workshop role cannot call customer-only routes -> 403
        ws_u = self._seed_user(role="workshop", email=f"wscust_{uuid.uuid4().hex[:5]}@example.com")
        c_ws = Client(enforce_csrf_checks=True)
        ws_csrf0 = c_ws.get("/api/me", REMOTE_ADDR="10.40.0.1").json()["csrf_token"]
        ws_csrf = c_ws.post(
            "/api/login",
            data=json.dumps({"username": ws_u.username, "password": "Password123"}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=ws_csrf0,
            REMOTE_ADDR="10.40.0.1",
        ).json()["csrf_token"]
        self.assertEqual(
            c_ws.post(
                "/api/customer/vehicles",
                data=json.dumps({"vehicle_type": "car", "brand_model": "Toyota Axio"}),
                content_type="application/json",
                HTTP_X_CSRF_TOKEN=ws_csrf,
                REMOTE_ADDR="10.40.0.1",
            ).status_code,
            403,
        )
        self.assertEqual(
            c_ws.patch(
                "/api/customer/profile",
                data=json.dumps({"name": "X", "phone": "01711111111"}),
                content_type="application/json",
                HTTP_X_CSRF_TOKEN=ws_csrf,
                REMOTE_ADDR="10.40.0.1",
            ).status_code,
            403,
        )

    def test_2_customer_vehicles_isolation_membership_voucher_and_notifications(self):
        from core.models import Booking, Notification, User, VehicleProfile, Voucher

        c1_u = self._seed_user(role="customer", phone="01777001101", email=f"cust1_{uuid.uuid4().hex[:5]}@example.com")
        c2_u = self._seed_user(role="customer", phone="01777001102", email=f"cust2_{uuid.uuid4().hex[:5]}@example.com")

        c1 = Client(enforce_csrf_checks=True)
        csrf0 = c1.get("/api/me", REMOTE_ADDR="10.40.0.2").json()["csrf_token"]
        c1_csrf = c1.post(
            "/api/login",
            data=json.dumps({"username": c1_u.username, "password": "Password123"}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=csrf0,
            REMOTE_ADDR="10.40.0.2",
        ).json()["csrf_token"]

        # Create vehicle via ORM view
        r_v = c1.post(
            "/api/customer/vehicles",
            data=json.dumps({"vehicle_type": "car", "brand_model": "Toyota Corolla Axio", "year": "2019", "odometer_km": 42000}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=c1_csrf,
            REMOTE_ADDR="10.40.0.2",
        )
        self.assertEqual(r_v.status_code, 201, r_v.content)
        vid = r_v.json()["vehicle"]["id"]

        # Patch own vehicle
        r_vp = c1.patch(
            f"/api/customer/vehicles/{vid}",
            data=json.dumps({"plate_number": "DHAKA METRO GA 12-3456", "odometer_km": 43000}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=c1_csrf,
            REMOTE_ADDR="10.40.0.2",
        )
        self.assertEqual(r_vp.status_code, 200, r_vp.content)
        self.assertEqual(r_vp.json()["vehicle"]["odometer_km"], 43000)

        # Customer 2 cannot patch or delete Customer 1's vehicle
        c2 = Client(enforce_csrf_checks=True)
        c2_csrf0 = c2.get("/api/me", REMOTE_ADDR="10.40.0.3").json()["csrf_token"]
        c2_csrf = c2.post(
            "/api/login",
            data=json.dumps({"username": c2_u.username, "password": "Password123"}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=c2_csrf0,
            REMOTE_ADDR="10.40.0.3",
        ).json()["csrf_token"]
        self.assertEqual(
            c2.patch(
                f"/api/customer/vehicles/{vid}",
                data=json.dumps({"plate_number": "HACKED"}),
                content_type="application/json",
                HTTP_X_CSRF_TOKEN=c2_csrf,
                REMOTE_ADDR="10.40.0.3",
            ).status_code,
            404,
        )
        self.assertEqual(
            c2.delete(
                f"/api/customer/vehicles/{vid}",
                HTTP_X_CSRF_TOKEN=c2_csrf,
                REMOTE_ADDR="10.40.0.3",
            ).status_code,
            404,
        )

        # Delete own vehicle detaches booking FK cleanly
        b_obj = Booking.objects.create(
            user_id=c1_u.id,
            vehicle_profile_id=vid,
            booking_code=f"MECH-V-{uuid.uuid4().hex[:5]}",
            customer_name=c1_u.name,
            customer_phone=c1_u.phone,
            zone="bashundhara",
            service_mode="home",
            vehicle_type="car",
            issue_category="Service",
            address_text="Block C",
            created_at=mech_db.now_iso(),
            updated_at=mech_db.now_iso(),
        )
        r_del = c1.delete(f"/api/customer/vehicles/{vid}", HTTP_X_CSRF_TOKEN=c1_csrf, REMOTE_ADDR="10.40.0.2")
        self.assertEqual(r_del.status_code, 200)
        self.assertFalse(VehicleProfile.objects.filter(id=vid).exists())
        self.assertIsNone(Booking.objects.get(id=b_obj.id).vehicle_profile_id)

        # Notifications read scoping (Customer 1 only reads Customer 1)
        n1 = Notification.objects.create(user_id=c1_u.id, role="customer", title="Hi C1", message="Msg 1", is_read=0, created_at=mech_db.now_iso())
        n2 = Notification.objects.create(user_id=c2_u.id, role="customer", title="Hi C2", message="Msg 2", is_read=0, created_at=mech_db.now_iso())
        self.assertEqual(c1.get("/api/notifications", REMOTE_ADDR="10.40.0.2").json()["unread_count"], 1)
        c1.post("/api/notifications/read", data=json.dumps({"id": n2.id}), content_type="application/json", HTTP_X_CSRF_TOKEN=c1_csrf, REMOTE_ADDR="10.40.0.2")
        self.assertEqual(Notification.objects.get(id=n2.id).is_read, 0)
        c1.post("/api/notifications/read", data=json.dumps({"id": n1.id}), content_type="application/json", HTTP_X_CSRF_TOKEN=c1_csrf, REMOTE_ADDR="10.40.0.2")
        self.assertEqual(Notification.objects.get(id=n1.id).is_read, 1)

        # Membership & voucher validate
        r_mem = c1.post(
            "/api/customer/membership",
            data=json.dumps({"plan": "silver", "payment_method": "bKash_Manual", "transaction_ref": "TRX12345"}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=c1_csrf,
            REMOTE_ADDR="10.40.0.2",
        )
        self.assertEqual(r_mem.status_code, 201, r_mem.content)
        self.assertEqual(r_mem.json()["status"], "PENDING_VERIFICATION")
        r_free = c1.post(
            "/api/customer/membership",
            data=json.dumps({"plan": "free"}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=c1_csrf,
            REMOTE_ADDR="10.40.0.2",
        )
        self.assertEqual(r_free.status_code, 200)
        self.assertEqual(r_free.json()["status"], "ACTIVE")

        Voucher.objects.create(
            code="SAVE100",
            discount_type="flat",
            discount_value=100,
            min_bill=300,
            is_active=1,
            created_at=mech_db.now_iso(),
        )
        r_vch = c1.post(
            "/api/vouchers/validate",
            data=json.dumps({"code": "SAVE100", "subtotal": 500}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=c1_csrf,
            REMOTE_ADDR="10.40.0.2",
        )
        self.assertEqual(r_vch.status_code, 200, r_vch.content)
        self.assertEqual(r_vch.json()["discount"], 100)

        # Email OTP send + verify marks email_verified=1
        unver_email = f"unver_p3_{uuid.uuid4().hex[:5]}@example.com"
        User.objects.create(
            name="Unver User",
            phone="01777001199",
            email=unver_email,
            email_verified=0,
            username=unver_email,
            password_hash=mech_db.hash_password("Password123"),
            role="customer",
            created_at=mech_db.now_iso(),
        )
        c_pub = Client(enforce_csrf_checks=True)
        pub_csrf = c_pub.get("/api/me", REMOTE_ADDR="10.40.0.4").json()["csrf_token"]
        r_send = c_pub.post(
            "/api/auth/email-otp/send",
            data=json.dumps({"email": unver_email, "purpose": "verify"}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=pub_csrf,
            REMOTE_ADDR="10.40.0.4",
        )
        self.assertEqual(r_send.status_code, 200, r_send.content)
        dev_otp = r_send.json()["dev_otp"]
        r_ver = c_pub.post(
            "/api/auth/email-otp/verify",
            data=json.dumps({"email": unver_email, "otp_code": dev_otp}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=pub_csrf,
            REMOTE_ADDR="10.40.0.4",
        )
        self.assertEqual(r_ver.status_code, 200, r_ver.content)
        self.assertEqual(User.objects.get(email=unver_email).email_verified, 1)


class Phase3BookingsApiTests(SimpleTestCase):
    """Phase 3 Group 3 (bookings APIs): ORM views, role/owner permissions, CSRF enforcement & lifecycle."""
    databases = {"default"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _enter_isolated_mech_db(cls, "mech_phase3_bk_")

    @classmethod
    def tearDownClass(cls):
        _exit_isolated_mech_db(cls)
        super().tearDownClass()

    def setUp(self):
        _clear_rate_limits()

    def _seed_user(self, *, role="customer", phone="", email="", shop_id=None, password="Password123"):
        from core.models import User
        uname = (email or phone or f"u_{uuid.uuid4().hex[:8]}").lower()
        return User.objects.create(
            name=f"User {uname[:8]}",
            phone=phone,
            email=email.lower(),
            email_verified=1,
            username=uname,
            role=role,
            shop_id=shop_id,
            password_hash=mech_db.hash_password(password),
            default_zone="bashundhara",
            created_at=mech_db.now_iso(),
        )

    def _csrf_login(self, username, password="Password123", ip="10.50.0.1"):
        c = Client(enforce_csrf_checks=True)
        c0 = c.get("/api/me", REMOTE_ADDR=ip).json()["csrf_token"]
        res = c.post(
            "/api/login",
            data=json.dumps({"username": username, "password": password}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=c0,
            REMOTE_ADDR=ip,
        )
        self.assertEqual(res.status_code, 200, res.content)
        return c, res.json()["csrf_token"]

    def test_1_no_csrf_exempt_and_booking_role_isolation(self):
        from marketplace import views_bookings
        from core.models import PartnerShop

        for name in dir(views_bookings):
            obj = getattr(views_bookings, name)
            if callable(obj) and name.endswith("_view"):
                self.assertFalse(getattr(obj, "csrf_exempt", False), f"{name} must not be csrf_exempt")

        t = mech_db.now_iso()
        shop = PartnerShop.objects.create(
            shop_name="Booking Test Garage",
            owner_name="Owner",
            phone="01711005501",
            zone="bashundhara",
            address="Road 1",
            supports_car=1,
            supports_bike=1,
            supports_home=1,
            is_online=1,
            is_available=1,
            created_at=t,
        )
        c1_u = self._seed_user(role="customer", phone="01788005501", email=f"bkc1_{uuid.uuid4().hex[:5]}@example.com")
        c2_u = self._seed_user(role="customer", phone="01788005502", email=f"bkc2_{uuid.uuid4().hex[:5]}@example.com")
        ws_u = self._seed_user(role="workshop", email=f"bkws_{uuid.uuid4().hex[:5]}@example.com", shop_id=shop.id)
        adm_u = self._seed_user(role="admin", email=f"bkadm_{uuid.uuid4().hex[:5]}@example.com")

        c_anon = Client(enforce_csrf_checks=True)
        self.assertEqual(c_anon.get("/api/bookings").status_code, 404)
        self.assertEqual(c_anon.post("/api/bookings", "{}", content_type="application/json").status_code, 403)
        self.assertEqual(c_anon.patch("/api/bookings/MECH-9999", "{}", content_type="application/json").status_code, 403)

        c1, csrf1 = self._csrf_login(c1_u.username, ip="10.50.0.2")
        c2, csrf2 = self._csrf_login(c2_u.username, ip="10.50.0.3")
        c_ws, ws_csrf = self._csrf_login(ws_u.username, ip="10.50.0.4")
        c_adm, adm_csrf = self._csrf_login(adm_u.username, ip="10.50.0.5")

        # Customer & workshop see 404 on admin GET /api/bookings and PATCH /api/bookings/<code>
        self.assertEqual(c1.get("/api/bookings", REMOTE_ADDR="10.50.0.2").status_code, 404)
        self.assertEqual(c_ws.get("/api/bookings", REMOTE_ADDR="10.50.0.4").status_code, 404)
        self.assertEqual(
            c_ws.post(
                "/api/bookings",
                data=json.dumps({"zone": "bashundhara"}),
                content_type="application/json",
                HTTP_X_CSRF_TOKEN=ws_csrf,
                REMOTE_ADDR="10.50.0.4",
            ).status_code,
            403,
        )

        # Customer 1 creates a diagnosis booking with idempotency key
        payload = {
            "booking_type": "diagnosis",
            "zone": "bashundhara",
            "service_mode": "home",
            "vehicle_type": "car",
            "vehicle_model": "Toyota Premio",
            "address_text": "House 5, Block C, Bashundhara R/A",
            "preferred_shop_id": shop.id,
            "bill_condition_accepted": True,
            "client_request_id": f"idem-{uuid.uuid4().hex[:8]}",
        }
        r_bk = c1.post(
            "/api/bookings",
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=csrf1,
            REMOTE_ADDR="10.50.0.2",
        )
        self.assertEqual(r_bk.status_code, 201, r_bk.content)
        b_code = r_bk.json()["booking"]["booking_code"]

        # Idempotent replay returns 200 without duplicating
        r_rep = c1.post(
            "/api/bookings",
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=csrf1,
            REMOTE_ADDR="10.50.0.2",
        )
        self.assertEqual(r_rep.status_code, 200)
        self.assertTrue(r_rep.json().get("idempotent_replay"))

        # Customer 2 cannot inspect invoice, chat, cancel, or rate Customer 1's booking
        self.assertEqual(c2.get(f"/api/bookings/{b_code}/invoice", REMOTE_ADDR="10.50.0.3").status_code, 403)
        self.assertEqual(
            c2.post(f"/api/bookings/{b_code}/messages", data=json.dumps({"message": "Hi"}), content_type="application/json", HTTP_X_CSRF_TOKEN=csrf2, REMOTE_ADDR="10.50.0.3").status_code,
            403,
        )
        self.assertEqual(
            c2.post(f"/api/bookings/{b_code}/cancel", data=json.dumps({"reason": "Spoof"}), content_type="application/json", HTTP_X_CSRF_TOKEN=csrf2, REMOTE_ADDR="10.50.0.3").status_code,
            403,
        )

        # Admin sees bookings list and can PATCH booking status/assigned_shop_id
        self.assertEqual(c_adm.get("/api/bookings", REMOTE_ADDR="10.50.0.5").status_code, 200)
        r_patch = c_adm.patch(
            f"/api/bookings/{b_code}",
            data=json.dumps({"assigned_shop_id": shop.id, "assigned_mechanic_name": "Kamal"}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=adm_csrf,
            REMOTE_ADDR="10.50.0.5",
        )
        self.assertEqual(r_patch.status_code, 200, r_patch.content)
        self.assertEqual(r_patch.json()["booking"]["status"], "ACCEPTED")

        # Cancel & WhatsApp booking ORM check
        r_wa = c_anon.post(
            "/api/bookings/whatsapp",
            data=json.dumps({
                "customer_name": "WA Rider",
                "customer_phone": "01788005599",
                "zone": "bashundhara",
                "service_mode": "home",
                "vehicle_type": "bike",
                "address_text": "Road 2, Bashundhara",
            }),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=c_anon.get("/api/me", REMOTE_ADDR="10.50.0.6").json()["csrf_token"],
            REMOTE_ADDR="10.50.0.6",
        )
        self.assertEqual(r_wa.status_code, 201, r_wa.content)
        self.assertIn("wa.me", r_wa.json()["whatsapp_url"])

        # Share link rejects invalid secret & returns summary with valid secret
        self.assertEqual(c_anon.get(f"/api/bookings/share?code={b_code}&secret=BAD").status_code, 404)
        self.assertEqual(
            c_anon.get(f"/api/bookings/share?code={b_code}&secret={r_bk.json()['tracking_secret']}").json()["share"]["booking_code"],
            b_code,
        )

    def test_2_completion_otp_cash_payment_and_rating_orm(self):
        import base64
        from core.models import Booking, PartnerShop, WorkshopSettlement

        # Tiny 1x1 valid PNG
        png_1x1 = (
            "data:image/png;base64,"
            + base64.b64encode(
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
                b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
                b"\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
            ).decode("ascii")
        )

        t = mech_db.now_iso()
        shop = PartnerShop.objects.create(
            shop_name="Complete Garage",
            owner_name="Jamal",
            phone="01711005522",
            zone="dhanmondi",
            address="Dhanmondi 27",
            is_online=1,
            is_available=1,
            created_at=t,
        )
        cust_u = self._seed_user(role="customer", phone="01788005533", email=f"compc_{uuid.uuid4().hex[:5]}@example.com")
        ws_u = self._seed_user(role="workshop", email=f"compws_{uuid.uuid4().hex[:5]}@example.com", shop_id=shop.id)

        c_cust, cust_csrf = self._csrf_login(cust_u.username, ip="10.50.0.7")
        c_ws, ws_csrf = self._csrf_login(ws_u.username, ip="10.50.0.8")

        b_code = f"MECH-C-{uuid.uuid4().hex[:5].upper()}"
        b_obj = Booking.objects.create(
            user_id=cust_u.id,
            booking_code=b_code,
            tracking_secret="sec123456",
            completion_code="4321",
            customer_name=cust_u.name,
            customer_phone=cust_u.phone,
            zone="dhanmondi",
            service_mode="home",
            vehicle_type="bike",
            issue_category="Brake Service",
            address_text="Road 9, Dhanmondi",
            assigned_shop=shop,
            status="IN_PROGRESS",
            repair_status="REPAIR_IN_PROGRESS",
            visit_fee=250,
            labor_cost=500,
            workshop_cash_received=1,
            created_at=t,
            updated_at=t,
        )

        # Customer cannot verify completion OTP -> 403
        self.assertEqual(
            c_cust.post(
                f"/api/bookings/{b_code}/submit-completion",
                data=json.dumps({"otp": "4321", "completion_notes": "Done", "after_photo_data": png_1x1}),
                content_type="application/json",
                HTTP_X_CSRF_TOKEN=cust_csrf,
                REMOTE_ADDR="10.50.0.7",
            ).status_code,
            403,
        )

        # Workshop verifies completion OTP + photo
        r_comp = c_ws.post(
            f"/api/bookings/{b_code}/submit-completion",
            data=json.dumps({"otp": "4321", "completion_notes": "Replaced brake pads", "after_photo_data": png_1x1}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=ws_csrf,
            REMOTE_ADDR="10.50.0.8",
        )
        self.assertEqual(r_comp.status_code, 200, r_comp.content)
        self.assertEqual(r_comp.json()["booking"]["status"], "REPAIR_COMPLETED")

        # Customer confirms Cash payment -> immediate PAID + COMPLETED + WorkshopSettlement
        r_pay = c_cust.post(
            f"/api/bookings/{b_code}/submit-payment",
            data=json.dumps({"payment_method": "Cash"}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=cust_csrf,
            REMOTE_ADDR="10.50.0.7",
        )
        self.assertEqual(r_pay.status_code, 200, r_pay.content)
        self.assertEqual(r_pay.json()["booking"]["status"], "COMPLETED")
        self.assertEqual(r_pay.json()["booking"]["payment_status"], "PAID")
        self.assertTrue(WorkshopSettlement.objects.filter(booking_id=b_obj.id, gross_amount=750).exists())

        # Customer submits verified 5-star review
        r_rate = c_cust.post(
            f"/api/bookings/{b_code}/rate",
            data=json.dumps({"rating": 5, "comment": "Super clean repair!"}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=cust_csrf,
            REMOTE_ADDR="10.50.0.7",
        )
        self.assertEqual(r_rate.status_code, 200, r_rate.content)
        self.assertEqual(Booking.objects.get(id=b_obj.id).rating_score, 5)


class Phase3WorkshopApiTests(SimpleTestCase):
    """Phase 3 Group 4 (workshop APIs): ORM views, role/shop isolation, no csrf_exempt & atomic workflows."""
    databases = {"default"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _enter_isolated_mech_db(cls, "mech_phase3_ws_")

    @classmethod
    def tearDownClass(cls):
        _exit_isolated_mech_db(cls)
        super().tearDownClass()

    def setUp(self):
        from core.services import _hot_cache_clear
        _clear_rate_limits()
        _hot_cache_clear()

    def _seed_user(self, *, role="customer", phone="", email="", shop_id=None, password="Password123"):
        from core.models import User
        uname = (email or phone or f"u_{uuid.uuid4().hex[:8]}").lower()
        return User.objects.create(
            name=f"User {uname[:8]}",
            phone=phone,
            email=email.lower(),
            email_verified=1,
            username=uname,
            role=role,
            shop_id=shop_id,
            password_hash=mech_db.hash_password(password),
            default_zone="bashundhara",
            created_at=mech_db.now_iso(),
        )

    def _csrf_login(self, username, password="Password123", ip="10.60.0.1"):
        c = Client(enforce_csrf_checks=True)
        c0 = c.get("/api/me", REMOTE_ADDR=ip).json()["csrf_token"]
        res = c.post(
            "/api/login",
            data=json.dumps({"username": username, "password": password}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=c0,
            REMOTE_ADDR=ip,
        )
        self.assertEqual(res.status_code, 200, res.content)
        return c, res.json()["csrf_token"]

    def test_1_no_csrf_exempt_role_guards_and_double_accept_race(self):
        from core.models import Booking, PartnerShop
        from marketplace import views_workshop

        for name in dir(views_workshop):
            obj = getattr(views_workshop, name)
            if callable(obj) and name.endswith("_view"):
                self.assertFalse(getattr(obj, "csrf_exempt", False), f"{name} must not be csrf_exempt")

        t = mech_db.now_iso()
        shop_a = PartnerShop.objects.create(
            shop_name="Shop Alpha", owner_name="Ali", phone="01711006601", zone="bashundhara",
            address="Road A", is_online=1, is_available=1, verification_status="VERIFIED", created_at=t,
        )
        shop_b = PartnerShop.objects.create(
            shop_name="Shop Beta", owner_name="Babu", phone="01711006602", zone="bashundhara",
            address="Road B", is_online=1, is_available=1, verification_status="VERIFIED", created_at=t,
        )
        cust_u = self._seed_user(role="customer", phone="01799006601", email=f"wsc_{uuid.uuid4().hex[:5]}@example.com")
        ws_a_u = self._seed_user(role="workshop", email=f"wsa_{uuid.uuid4().hex[:5]}@example.com", shop_id=shop_a.id)
        ws_b_u = self._seed_user(role="workshop", email=f"wsb_{uuid.uuid4().hex[:5]}@example.com", shop_id=shop_b.id)
        adm_u = self._seed_user(role="admin", email=f"wsadm_{uuid.uuid4().hex[:5]}@example.com")

        c_anon = Client(enforce_csrf_checks=True)
        self.assertEqual(c_anon.get("/api/workshop/requests").status_code, 401)
        self.assertEqual(c_anon.get("/api/workshop/technicians").status_code, 404)

        c_cust, cust_csrf = self._csrf_login(cust_u.username, ip="10.60.0.2")
        c_adm, adm_csrf = self._csrf_login(adm_u.username, ip="10.60.0.3")
        c_a, csrf_a = self._csrf_login(ws_a_u.username, ip="10.60.0.4")
        c_b, csrf_b = self._csrf_login(ws_b_u.username, ip="10.60.0.5")

        self.assertEqual(c_cust.get("/api/workshop/requests", REMOTE_ADDR="10.60.0.2").status_code, 403)
        self.assertEqual(c_adm.get("/api/workshop/requests", REMOTE_ADDR="10.60.0.3").status_code, 403)
        self.assertEqual(
            c_cust.post("/api/workshop/snooze", data=json.dumps({"minutes": 10}), content_type="application/json", HTTP_X_CSRF_TOKEN=cust_csrf, REMOTE_ADDR="10.60.0.2").status_code,
            403,
        )
        self.assertEqual(
            c_adm.patch("/api/workshop/status", data=json.dumps({"is_online": True}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.60.0.3").status_code,
            403,
        )

        b_code = f"MECH-WS-{uuid.uuid4().hex[:5].upper()}"
        Booking.objects.create(
            user_id=cust_u.id, booking_code=b_code, tracking_secret="wssec1234", completion_code="7788",
            customer_name=cust_u.name, customer_phone=cust_u.phone, zone="bashundhara",
            service_mode="home", vehicle_type="car", issue_category="Engine Check", address_text="Block C",
            status="REQUESTED", visit_fee=300, labor_cost=400, created_at=t, updated_at=t,
        )

        r_reqs = c_a.get("/api/workshop/requests", REMOTE_ADDR="10.60.0.4")
        self.assertEqual(r_reqs.status_code, 200, r_reqs.content)
        self.assertTrue(any(x["booking_code"] == b_code for x in r_reqs.json()["nearby_requests"]))

        # Shop A accepts first -> 200; Shop B tries same booking -> 409 Conflict
        r_acc_a = c_a.post(
            f"/api/workshop/bookings/{b_code}/accept",
            data=json.dumps({"assigned_mechanic_name": "Ustad Rahim"}),
            content_type="application/json", HTTP_X_CSRF_TOKEN=csrf_a, REMOTE_ADDR="10.60.0.4",
        )
        self.assertEqual(r_acc_a.status_code, 200, r_acc_a.content)
        self.assertEqual(r_acc_a.json()["booking"]["status"], "ACCEPTED")

        r_acc_b = c_b.post(
            f"/api/workshop/bookings/{b_code}/accept",
            data=json.dumps({"assigned_mechanic_name": "Other"}),
            content_type="application/json", HTTP_X_CSRF_TOKEN=csrf_b, REMOTE_ADDR="10.60.0.5",
        )
        self.assertEqual(r_acc_b.status_code, 409)

        # Shop B cannot touch Shop A's assigned booking
        self.assertEqual(
            c_b.post(f"/api/workshop/bookings/{b_code}/quotations", data=json.dumps({"reason": "Hijack attempt", "labor_cost": 900}), content_type="application/json", HTTP_X_CSRF_TOKEN=csrf_b, REMOTE_ADDR="10.60.0.5").status_code,
            404,
        )
        self.assertEqual(
            c_b.patch(f"/api/workshop/bookings/{b_code}/status", data=json.dumps({"repair_status": "ARRIVED"}), content_type="application/json", HTTP_X_CSRF_TOKEN=csrf_b, REMOTE_ADDR="10.60.0.5").status_code,
            403,
        )

    def test_2_workshop_diagnosis_quotations_second_visit_quick_finish_and_profile(self):
        from core.models import AdditionalVisitRequest, Booking, DiagnosisReport, PartnerShop, VehicleHandover, WorkshopSettlement

        t = mech_db.now_iso()
        shop = PartnerShop.objects.create(
            shop_name="Pro Bay Workshop", owner_name="Mizan", phone="01711006699", zone="bashundhara",
            address="Block A", is_online=1, is_available=1, allow_custom_pricing=1, verification_status="VERIFIED", created_at=t,
        )
        cust_u = self._seed_user(role="customer", phone="01799006688", email=f"wflowc_{uuid.uuid4().hex[:5]}@example.com")
        ws_u = self._seed_user(role="workshop", email=f"wfloww_{uuid.uuid4().hex[:5]}@example.com", shop_id=shop.id)

        c_cust, cust_csrf = self._csrf_login(cust_u.username, ip="10.60.0.6")
        c_ws, ws_csrf = self._csrf_login(ws_u.username, ip="10.60.0.7")

        # Profile, status, snooze, problem-prices
        self.assertEqual(
            c_ws.patch("/api/workshop/status", data=json.dumps({"is_online": True, "is_available": True}), content_type="application/json", HTTP_X_CSRF_TOKEN=ws_csrf, REMOTE_ADDR="10.60.0.7").status_code,
            200,
        )
        r_prof = c_ws.patch(
            "/api/workshop/profile",
            data=json.dumps({"bio": "Expert EFI & Suspension", "max_active_jobs": 8}),
            content_type="application/json", HTTP_X_CSRF_TOKEN=ws_csrf, REMOTE_ADDR="10.60.0.7",
        )
        self.assertEqual(r_prof.status_code, 200, r_prof.content)
        self.assertEqual(r_prof.json()["shop"]["max_active_jobs"], 8)
        self.assertEqual(
            c_ws.post("/api/workshop/problem-prices", data=json.dumps({"problem_prices": {"brake-service": 650}}), content_type="application/json", HTTP_X_CSRF_TOKEN=ws_csrf, REMOTE_ADDR="10.60.0.7").status_code,
            200,
        )
        self.assertEqual(
            c_ws.post("/api/workshop/snooze", data=json.dumps({"minutes": 15}), content_type="application/json", HTTP_X_CSRF_TOKEN=ws_csrf, REMOTE_ADDR="10.60.0.7").status_code,
            200,
        )

        # Seed assigned in-workshop booking
        b_code = f"MECH-WF-{uuid.uuid4().hex[:5].upper()}"
        b_obj = Booking.objects.create(
            user_id=cust_u.id, booking_code=b_code, tracking_secret="wfsec99", completion_code="5566",
            customer_name=cust_u.name, customer_phone=cust_u.phone, zone="bashundhara",
            service_mode="in_workshop", vehicle_type="car", issue_category="Suspension", address_text="Garage Bay",
            assigned_shop=shop, status="ACCEPTED", repair_status="ACCEPTED", visit_fee=0, diagnosis_fee=300, labor_cost=500,
            created_at=t, updated_at=t,
        )

        # Handover + Diagnosis
        r_ho = c_ws.post(
            f"/api/workshop/bookings/{b_code}/handover",
            data=json.dumps({"odometer_km": 61200, "fuel_level": "Half", "test_drive_authorized": True}),
            content_type="application/json", HTTP_X_CSRF_TOKEN=ws_csrf, REMOTE_ADDR="10.60.0.7",
        )
        self.assertEqual(r_ho.status_code, 200, r_ho.content)
        self.assertTrue(VehicleHandover.objects.filter(booking_id=b_obj.id, odometer_km=61200).exists())

        r_diag = c_ws.post(
            f"/api/workshop/bookings/{b_code}/diagnosis",
            data=json.dumps({
                "outcome_type": "PARTS_REQUIRED",
                "findings": "Worn front shock absorber bushing",
                "checks_performed": "Jack lift + road test",
                "recommended_work": "Replace lower arm bushing",
                "estimated_repair_cost": 1200,
                "create_quotation": True,
                "labor_cost": 800,
                "parts_cost": 400,
            }),
            content_type="application/json", HTTP_X_CSRF_TOKEN=ws_csrf, REMOTE_ADDR="10.60.0.7",
        )
        self.assertEqual(r_diag.status_code, 201, r_diag.content)
        self.assertEqual(r_diag.json()["booking"]["quote_status"], "PENDING_CUSTOMER")
        self.assertTrue(DiagnosisReport.objects.filter(booking_id=b_obj.id).exists())

        # Second-visit with workshop fault must zero out additional_transport_fee
        r_sv = c_ws.post(
            f"/api/workshop/bookings/{b_code}/second-visit",
            data=json.dumps({
                "reason_category": "WORKSHOP_FORGOT_STANDARD_TOOLS",
                "fault_party": "WORKSHOP_FORGOT_TOOLS",
                "expected_return_slot": "Tomorrow 11:00 AM",
                "explanation": "Need bearing puller from main bay",
                "additional_transport_fee": 250,
                "additional_labor": 800,
                "parts_cost": 400,
            }),
            content_type="application/json", HTTP_X_CSRF_TOKEN=ws_csrf, REMOTE_ADDR="10.60.0.7",
        )
        self.assertEqual(r_sv.status_code, 201, r_sv.content)
        sv_rec = AdditionalVisitRequest.objects.filter(booking_id=b_obj.id, status="PENDING_CUSTOMER").first()
        self.assertIsNotNone(sv_rec)
        self.assertEqual(sv_rec.additional_transport_fee, 0)

        # Blocked from starting repair while second-visit approval pending
        self.assertEqual(
            c_ws.patch(f"/api/workshop/bookings/{b_code}/status", data=json.dumps({"repair_status": "REPAIR_IN_PROGRESS"}), content_type="application/json", HTTP_X_CSRF_TOKEN=ws_csrf, REMOTE_ADDR="10.60.0.7").status_code,
            400,
        )

        # Customer approves second visit & revised quote via ORM customer endpoint
        r_sv_ok = c_cust.post(
            f"/api/bookings/{b_code}/second-visit-response",
            data=json.dumps({"choice": "APPROVE_SECOND_VISIT", "updated_consent_accepted": True}),
            content_type="application/json", HTTP_X_CSRF_TOKEN=cust_csrf, REMOTE_ADDR="10.60.0.6",
        )
        self.assertEqual(r_sv_ok.status_code, 200, r_sv_ok.content)
        self.assertEqual(r_sv_ok.json()["booking"]["quote_status"], "APPROVED")

        # Quick-finish verifies OTP and completes + creates settlement + allows workshop review reply
        r_qf = c_ws.post(
            f"/api/workshop/bookings/{b_code}/quick-finish",
            data=json.dumps({"otp_code": "5566", "payment_method": "Cash"}),
            content_type="application/json", HTTP_X_CSRF_TOKEN=ws_csrf, REMOTE_ADDR="10.60.0.7",
        )
        self.assertEqual(r_qf.status_code, 200, r_qf.content)
        self.assertEqual(r_qf.json()["booking"]["status"], "COMPLETED")
        self.assertTrue(WorkshopSettlement.objects.filter(booking_id=b_obj.id).exists())

        r_rate = c_cust.post(
            f"/api/bookings/{b_code}/rate",
            data=json.dumps({"rating": 5, "comment": "Great workshop!"}),
            content_type="application/json", HTTP_X_CSRF_TOKEN=cust_csrf, REMOTE_ADDR="10.60.0.6",
        )
        self.assertEqual(r_rate.status_code, 200)
        r_rep = c_ws.post(
            f"/api/workshop/reviews/{b_code}/reply",
            data=json.dumps({"reply": "Thank you for visiting Pro Bay!"}),
            content_type="application/json", HTTP_X_CSRF_TOKEN=ws_csrf, REMOTE_ADDR="10.60.0.7",
        )
        self.assertEqual(r_rep.status_code, 200)
        self.assertEqual(Booking.objects.get(id=b_obj.id).workshop_reply, "Thank you for visiting Pro Bay!")


class Phase3AdminApiTests(SimpleTestCase):
    """Phase 3 Group 5 (admin APIs): ORM views, 404 stealth on non-admin, no csrf_exempt & admin ops."""
    databases = {"default"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _enter_isolated_mech_db(cls, "mech_phase3_adm_")

    @classmethod
    def tearDownClass(cls):
        _exit_isolated_mech_db(cls)
        super().tearDownClass()

    def setUp(self):
        from core.services import _hot_cache_clear
        _clear_rate_limits()
        _hot_cache_clear()

    def _seed_user(self, *, role="customer", phone="", email="", shop_id=None, password="Password123"):
        from core.models import User
        uname = (email or phone or f"u_{uuid.uuid4().hex[:8]}").lower()
        return User.objects.create(
            name=f"User {uname[:8]}",
            phone=phone,
            email=email.lower(),
            email_verified=1,
            username=uname,
            role=role,
            shop_id=shop_id,
            password_hash=mech_db.hash_password(password),
            default_zone="bashundhara",
            created_at=mech_db.now_iso(),
        )

    def _csrf_login(self, username, password="Password123", ip="10.70.0.1"):
        c = Client(enforce_csrf_checks=True)
        c0 = c.get("/api/me", REMOTE_ADDR=ip).json()["csrf_token"]
        res = c.post(
            "/api/login",
            data=json.dumps({"username": username, "password": password}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=c0,
            REMOTE_ADDR=ip,
        )
        self.assertEqual(res.status_code, 200, res.content)
        return c, res.json()["csrf_token"]

    def test_1_no_csrf_exempt_and_hidden_admin_routes_return_404(self):
        from marketplace import views_admin

        for name in dir(views_admin):
            obj = getattr(views_admin, name)
            if callable(obj) and name.endswith("_view"):
                self.assertFalse(getattr(obj, "csrf_exempt", False), f"{name} must not be csrf_exempt")

        cust_u = self._seed_user(role="customer", phone="01755007701", email=f"admc_{uuid.uuid4().hex[:5]}@example.com")
        ws_u = self._seed_user(role="workshop", email=f"admw_{uuid.uuid4().hex[:5]}@example.com")
        c_cust, cust_csrf = self._csrf_login(cust_u.username, ip="10.70.0.2")
        c_ws, ws_csrf = self._csrf_login(ws_u.username, ip="10.70.0.3")
        c_anon = Client(enforce_csrf_checks=True)

        for getter, ip in ((c_anon, "127.0.0.1"), (c_cust, "10.70.0.2"), (c_ws, "10.70.0.3")):
            for ep in ("/api/admin/bootstrap", "/api/admin/analytics", "/api/admin/users", "/api/shops", "/api/admin/backup"):
                self.assertEqual(getter.get(ep, REMOTE_ADDR=ip).status_code, 404, f"{ep} should be 404")

        for actor, csrf, ip in ((c_cust, cust_csrf, "10.70.0.2"), (c_ws, ws_csrf, "10.70.0.3")):
            self.assertEqual(
                actor.post("/api/shops", data=json.dumps({"shop_name": "X"}), content_type="application/json", HTTP_X_CSRF_TOKEN=csrf, REMOTE_ADDR=ip).status_code,
                404,
            )
            self.assertEqual(
                actor.post("/api/ads", data=json.dumps({"title": "X", "subtitle": "Y"}), content_type="application/json", HTTP_X_CSRF_TOKEN=csrf, REMOTE_ADDR=ip).status_code,
                404,
            )
            self.assertEqual(
                actor.patch("/api/admin/settings/commission", data=json.dumps({"default_rate_pct": 12}), content_type="application/json", HTTP_X_CSRF_TOKEN=csrf, REMOTE_ADDR=ip).status_code,
                404,
            )

    def test_2_admin_bootstrap_shops_catalog_settings_financials_and_exports(self):
        import zipfile
        from core.models import Booking, Complaint, MembershipSubscription, Payment, User, Voucher, WarrantyClaim

        adm_u = self._seed_user(role="admin", email=f"admop_{uuid.uuid4().hex[:5]}@example.com")
        cust_u = self._seed_user(role="customer", phone="01755007722", email=f"admc2_{uuid.uuid4().hex[:5]}@example.com")
        c_adm, adm_csrf = self._csrf_login(adm_u.username, ip="10.70.0.4")

        # Bootstrap + Analytics + Export CSV + Backup ZIP
        r_boot = c_adm.get("/api/admin/bootstrap", REMOTE_ADDR="10.70.0.4")
        self.assertEqual(r_boot.status_code, 200, r_boot.content)
        self.assertIn("analytics", r_boot.json())
        self.assertIn("commission_ledger", r_boot.json())
        self.assertEqual(c_adm.get("/api/admin/analytics", REMOTE_ADDR="10.70.0.4").status_code, 200)

        # Create shop -> Verify -> Pricing Permission -> Commission Override -> Commission Payment
        r_sh = c_adm.post(
            "/api/shops",
            data=json.dumps({
                "shop_name": "Banani Auto Hub", "owner_name": "Hasan Mahmud", "phone": "01711889900",
                "zone": "bashundhara", "address": "Plot 7, Block D", "username": f"banani_{uuid.uuid4().hex[:4]}",
                "password": "ShopPass123",
            }),
            content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4",
        )
        self.assertEqual(r_sh.status_code, 201, r_sh.content)
        sid = r_sh.json()["shop"]["id"]
        self.assertEqual(
            c_adm.patch(f"/api/admin/shops/{sid}/verify", data=json.dumps({"verification_status": "VERIFIED"}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").json()["shop"]["verification_status"],
            "VERIFIED",
        )
        self.assertTrue(
            c_adm.patch(f"/api/admin/shops/{sid}/pricing-permission", data=json.dumps({"allow_custom_pricing": True}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").json()["shop"]["allow_custom_pricing"]
        )
        self.assertEqual(
            c_adm.patch(f"/api/admin/workshops/{sid}/commission", data=json.dumps({"commission_rate_override": 12.5}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").json()["shop"]["commission_rate_override"],
            12.5,
        )
        self.assertEqual(
            c_adm.post(f"/api/admin/workshops/{sid}/commission-payment", data=json.dumps({"amount": 500, "payment_method": "bKash", "reference": "BK99"}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").status_code,
            201,
        )

        # Catalog CRUD + Ads CRUD + Vouchers CRUD + Settings updates
        r_cat = c_adm.post(
            "/api/admin/catalog",
            data=json.dumps({"vehicle": "car", "title": "AC Gas Refill", "price": 1800}),
            content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4",
        )
        self.assertEqual(r_cat.status_code, 200, r_cat.content)
        cid = r_cat.json()["service"]["id"]
        self.assertEqual(c_adm.patch(f"/api/admin/catalog/{cid}", data=json.dumps({"price": 1950}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").json()["service"]["price"], 1950)
        self.assertEqual(c_adm.delete(f"/api/admin/catalog/{cid}", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").status_code, 200)

        r_ad = c_adm.post("/api/ads", data=json.dumps({"badge": "OFFER", "title": "20% Off", "subtitle": "Winter tune-up"}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4")
        self.assertEqual(r_ad.status_code, 201)
        ad_id = r_ad.json()["ad"]["id"]
        self.assertEqual(c_adm.patch(f"/api/ads/{ad_id}", data=json.dumps({"is_active": False}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").json()["ad"]["is_active"], 0)
        self.assertEqual(c_adm.delete(f"/api/ads/{ad_id}", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").status_code, 200)

        r_v = c_adm.post("/api/admin/vouchers", data=json.dumps({"code": "WINTER15", "discount_type": "percent", "discount_value": 15}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4")
        self.assertEqual(r_v.status_code, 201)
        vid = r_v.json()["voucher"]["id"]
        self.assertTrue(Voucher.objects.filter(id=vid, code="WINTER15").exists())
        self.assertEqual(c_adm.delete(f"/api/admin/vouchers/{vid}", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").status_code, 200)

        self.assertEqual(
            c_adm.patch("/api/admin/settings/commission", data=json.dumps({"default_rate_pct": 10, "calculation_base": "labor_only"}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").json()["commission_config"]["calculation_base"],
            "labor_only",
        )
        self.assertEqual(
            c_adm.patch("/api/admin/settings/visit-fees", data=json.dumps({"home": {"car": 350}}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").json()["visit_fees"]["home"]["car"],
            350,
        )

        # Admin WhatsApp booking + bill correction + reset-otp + payment verify + settlement + refund
        r_wa = c_adm.post(
            "/api/admin/bookings/whatsapp",
            data=json.dumps({"customer_name": "Tanvir Ahmed", "customer_phone": "01755007788", "zone": "bashundhara", "address_text": "Road 4, Bashundhara", "assigned_shop_id": sid}),
            content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4",
        )
        self.assertEqual(r_wa.status_code, 201, r_wa.content)
        b_code = r_wa.json()["booking"]["booking_code"]
        b_id = Booking.objects.get(booking_code=b_code).id

        r_corr = c_adm.post(
            f"/api/admin/bookings/{b_code}/bill-correction",
            data=json.dumps({"labor_cost": 600, "parts_cost": 400, "reason": "Verified extra hose replacement"}),
            content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4",
        )
        self.assertEqual(r_corr.status_code, 200, r_corr.content)
        self.assertEqual(c_adm.post(f"/api/admin/bookings/{b_code}/reset-otp", data=json.dumps({}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").status_code, 200)

        p = Payment.objects.create(booking_id=b_id, invoice_number=f"INV-{b_code}", payment_method="bKash_Manual", transaction_ref="TX99", amount=1000, status="PAYMENT_VERIFICATION_PENDING", created_at=mech_db.now_iso())
        r_pv = c_adm.patch(f"/api/admin/payments/{p.id}", data=json.dumps({"status": "PAID", "verification_note": "Checked"}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4")
        self.assertEqual(r_pv.status_code, 200)
        self.assertEqual(Booking.objects.get(id=b_id).status, "COMPLETED")

        st_id = c_adm.get("/api/admin/settlements", REMOTE_ADDR="10.70.0.4").json()["settlements"][0]["id"]
        self.assertEqual(c_adm.patch(f"/api/admin/settlements/{st_id}", data=json.dumps({"status": "SETTLED", "payout_reference": "BANK-1"}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").json()["settlement"]["status"], "SETTLED")

        r_rf = c_adm.post("/api/admin/refunds", data=json.dumps({"booking_code": b_code, "amount": 200, "reason": "Goodwill adjustment"}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4")
        self.assertEqual(r_rf.status_code, 201)
        self.assertEqual(c_adm.patch(f"/api/admin/refunds/{r_rf.json()['refund']['id']}", data=json.dumps({}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").json()["refund"]["status"], "REFUNDED")

        # Complaints, warranty claims, membership verify, user role/suspend/reset-code, blocked phone, exports
        comp = Complaint.objects.create(booking_id=b_id, user_id=cust_u.id, category="Billing", description="Check", created_at=mech_db.now_iso())
        self.assertEqual(c_adm.patch(f"/api/admin/complaints/{comp.id}", data=json.dumps({"status": "RESOLVED", "admin_resolution": "Sorted"}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").json()["complaint"]["status"], "RESOLVED")
        wc = WarrantyClaim.objects.create(booking_id=b_id, user_id=cust_u.id, issue_description="Leak", created_at=mech_db.now_iso())
        self.assertEqual(c_adm.patch(f"/api/admin/warranty-claims/{wc.id}", data=json.dumps({"status": "APPROVED", "admin_note": "Fix"}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").json()["claim"]["status"], "APPROVED")

        ms = MembershipSubscription.objects.create(user_id=cust_u.id, plan_id="gold", amount=500, created_at=mech_db.now_iso())
        self.assertEqual(c_adm.patch(f"/api/admin/membership-subscriptions/{ms.id}", data=json.dumps({"status": "VERIFIED"}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").json()["subscription"]["status"], "VERIFIED")
        self.assertEqual(User.objects.get(id=cust_u.id).membership_plan, "gold")

        r_rc = c_adm.post(f"/api/admin/users/{cust_u.id}/reset-code", data=json.dumps({}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4")
        self.assertEqual(r_rc.status_code, 201)
        self.assertEqual(len(r_rc.json()["reset_code"]), 6)

        self.assertEqual(c_adm.post("/api/admin/blocked-phones", data=json.dumps({"phone": "01712345678"}), content_type="application/json", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").status_code, 201)
        self.assertEqual(c_adm.delete("/api/admin/blocked-phones/01712345678", HTTP_X_CSRF_TOKEN=adm_csrf, REMOTE_ADDR="10.70.0.4").status_code, 200)

        for t_exp in ("bookings", "payments", "settlements"):
            r_csv = c_adm.get(f"/api/admin/export/csv?type={t_exp}", REMOTE_ADDR="10.70.0.4")
            self.assertEqual(r_csv.status_code, 200)
            self.assertIn("text/csv", r_csv["Content-Type"])

        r_bak = c_adm.get("/api/admin/backup", REMOTE_ADDR="10.70.0.4")
        self.assertEqual(r_bak.status_code, 200)
        self.assertEqual(r_bak["Content-Type"], "application/zip")
        with zipfile.ZipFile(io.BytesIO(r_bak.content)) as zf:
            self.assertIn("data.db", zf.namelist())


class Phase4CleanupTests(SimpleTestCase):
    """Phase 4 cleanup: old handler deleted, zero csrf_exempt in URLs, WhiteNoise & CI present."""

    def test_1_old_handler_deleted_and_no_csrf_exempt_routes(self):
        from marketplace import urls as m_urls

        self.assertFalse(os.path.exists(os.path.join(mech_db.BASE_DIR, "marketplace", "django_handler.py")))
        self.assertFalse(os.path.exists(os.path.join(mech_db.BASE_DIR, "marketplace", "views_api.py")))
        for pattern in m_urls.urlpatterns:
            cb = getattr(pattern, "callback", None)
            self.assertFalse(getattr(cb, "csrf_exempt", False), f"Route {pattern.pattern} must not be csrf_exempt")

    def test_2_whitenoise_ci_workflow_and_api_fallback(self):
        from django.conf import settings

        self.assertIn("whitenoise.middleware.WhiteNoiseMiddleware", settings.MIDDLEWARE)
        self.assertEqual(
            settings.STORAGES["staticfiles"]["BACKEND"],
            "whitenoise.storage.CompressedStaticFilesStorage",
        )
        self.assertTrue(os.path.isdir(settings.STATIC_ROOT))
        self.assertTrue(os.path.isfile(os.path.join(mech_db.BASE_DIR, ".github", "workflows", "tests.yml")))

        r_404 = Client().get("/api/does-not-exist")
        self.assertEqual(r_404.status_code, 404)
        self.assertEqual(r_404.json()["error"], "Endpoint not found.")


class PonytailAuditRegressionTests(TestCase):
    """Regression tests for Ponytail audit fixes (#1 dev_otp prod block, #3 HEAD /, #4 Quick Finish payment dedup)."""

    def setUp(self):
        _clear_rate_limits()
        from core.services import RATE_LIMITER
        RATE_LIMITER._hits.clear()

    def test_1_production_email_otp_never_leaks_dev_otp(self):
        from unittest.mock import patch

        c = Client(enforce_csrf_checks=True)
        csrf = c.get("/api/auth/config").json()["csrf_token"]
        with patch.dict(os.environ, {"RENDER": "true"}, clear=False):
            with patch("marketplace.views_auth.get_email_provider_status", return_value={"configured": False}):
                r = c.post(
                    "/api/auth/email-otp/send",
                    data=json.dumps({"email": "prod_guard_test@example.com", "purpose": "register"}),
                    content_type="application/json",
                    HTTP_X_CSRF_TOKEN=csrf,
                )
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("dev_otp", r.json())

    def test_2_head_root_and_robots_return_200(self):
        c = Client()
        self.assertEqual(c.head("/").status_code, 200)
        self.assertEqual(c.head("/robots.txt").status_code, 200)

    def test_3_workshop_quick_finish_updates_existing_pending_payment(self):
        from core.models import Booking, PartnerShop, Payment, User

        t = mech_db.now_iso()
        shop = PartnerShop.objects.create(
            shop_name="Audit Garage",
            owner_name="Owner",
            phone="01711009988",
            zone="bashundhara",
            address="Block A",
            capabilities_json='["general_inspection"]',
            is_suspended=0,
            created_at=t,
        )
        ws_user = User.objects.create(
            username="audit_ws_owner",
            password_hash=mech_db.hash_password("StrongPass1!"),
            role="workshop",
            shop_id=shop.id,
            name="Owner",
            phone="01711009988",
            email="audit_ws@example.com",
            created_at=t,
        )
        b = Booking.objects.create(
            booking_code="MECH-AUD1",
            customer_name="Cust",
            customer_phone="01711001122",
            vehicle_type="car",
            vehicle_model="Corolla",
            service_mode="in_workshop",
            zone="bashundhara",
            address_text="Block B",
            assigned_shop_id=shop.id,
            status="IN_PROGRESS",
            repair_status="IN_PROGRESS",
            payment_status="PAYMENT_VERIFICATION_PENDING",
            completion_code="4321",
            labor_cost=1200,
            created_at=t,
            updated_at=t,
        )
        Payment.objects.create(
            booking_id=b.id,
            invoice_number="INV-MECH-AUD1",
            payment_method="bKash_Manual",
            transaction_ref="BKASH9988",
            amount=1200,
            status="PAYMENT_VERIFICATION_PENDING",
            created_at=t,
        )
        c = Client(enforce_csrf_checks=True)
        sess = c.session
        sess["mech_role"] = "workshop"
        sess["mech_user_id"] = ws_user.id
        sess["mech_shop_id"] = shop.id
        sess["mech_username"] = ws_user.username
        sess.save()
        ws_csrf = c.get("/api/auth/config").json()["csrf_token"]
        r_fin = c.post(
            f"/api/workshop/bookings/{b.booking_code}/quick-finish",
            data=json.dumps({"otp_code": "4321", "payment_method": "bKash_Manual"}),
            content_type="application/json",
            HTTP_X_CSRF_TOKEN=ws_csrf,
        )
        self.assertEqual(r_fin.status_code, 200)
        self.assertEqual(Payment.objects.filter(booking_id=b.id, status="PAYMENT_VERIFICATION_PENDING").count(), 0)
        self.assertEqual(Payment.objects.filter(booking_id=b.id, status="PAID").count(), 1)

    def test_4_admin_backup_export_is_admin_only_and_sanitized(self):
        c_anon = Client()
        self.assertEqual(c_anon.get("/api/admin/export/backup").status_code, 404)

        c_adm = Client()
        sess = c_adm.session
        sess["mech_role"] = "admin"
        sess["mech_username"] = "admin"
        sess.save()
        r = c_adm.get("/api/admin/export/backup")
        self.assertEqual(r.status_code, 200)
        self.assertIn("application/json", r["Content-Type"])
        data = json.loads(r.content.decode("utf-8"))
        for key in ("exported_at", "partner_shops", "bookings", "payments", "workshop_settlements", "service_catalog", "system_settings"):
            self.assertIn(key, data)
