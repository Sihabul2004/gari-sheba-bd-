import io
import json
import os
import tempfile
import time
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from django.test import Client, SimpleTestCase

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


class Phase0SecurityTests(SimpleTestCase):
    """Phase 0 security & correctness regression tests (no production DB touched)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._orig_data_dir = mech_db.DATA_DIR
        cls._orig_db_path = mech_db.DB_PATH
        cls._orig_use_pg = mech_db.USE_POSTGRES
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="mech_phase0_test_")
        mech_db.DATA_DIR = cls._tmpdir.name
        mech_db.DB_PATH = os.path.join(cls._tmpdir.name, "test_mech.db")
        mech_db.USE_POSTGRES = False
        mech_db.init_db()

    @classmethod
    def tearDownClass(cls):
        mech_db.DATA_DIR = cls._orig_data_dir
        mech_db.DB_PATH = cls._orig_db_path
        mech_db.USE_POSTGRES = cls._orig_use_pg
        cls._tmpdir.cleanup()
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

        with patch("marketplace.django_handler.get_google_client_id", return_value="test-google-client-id"), patch(
            "marketplace.django_handler.urllib.request.urlopen", return_value=_FakeResp(fake_token_payload)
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
