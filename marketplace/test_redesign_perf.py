import concurrent.futures
import html as html_mod
import json
import os
import re
import sqlite3
import tempfile
import uuid

from django.core.management import call_command
from django.db import connections
from django.test import Client, SimpleTestCase

os.environ.setdefault("MECH_SKIP_DOTENV", "1")

import core.db as mech_db
import core.http as mech_http
from core.middleware import CSP_HEADER
from core.models import Booking, PartnerShop, Payment, User
from core.services import (
    ADMIN_PATH,
    PUBLIC_DIR,
    _hot_cache_clear,
    orm_find_active_unpaid_booking,
    serialize_bookings_batch,
)


def _clear_rate_limits():
    for attr in dir(mech_http):
        if "RATE" in attr or "LIMIT" in attr or "BUCKET" in attr:
            val = getattr(mech_http, attr, None)
            if isinstance(val, dict):
                val.clear()
    try:
        from core.services import RATE_LIMITER
        with RATE_LIMITER._lock:
            RATE_LIMITER._hits.clear()
    except Exception:
        pass


class RedesignPerfAcceptanceTests(SimpleTestCase):
    """Milestone M5 black-box acceptance & performance regression tests."""

    databases = {"default"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._orig_data_dir = mech_db.DATA_DIR
        cls._orig_db_path = mech_db.DB_PATH
        cls._orig_use_pg = mech_db.USE_POSTGRES
        cls._orig_dj_name = connections["default"].settings_dict["NAME"]
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="mech_m5_test_")
        mech_db.DATA_DIR = cls._tmpdir.name
        mech_db.DB_PATH = os.path.join(cls._tmpdir.name, "test_mech_m5.db")
        mech_db.USE_POSTGRES = False
        mech_db.init_db()
        conn = connections["default"]
        conn.settings_dict["NAME"] = mech_db.DB_PATH
        if conn.connection is not None:
            conn.connection.close()
            conn.connection = None
        call_command("migrate", "--fake-initial", "--noinput", verbosity=0)

        cls._shop = PartnerShop.objects.create(
            shop_name="M5 Test Garage",
            owner_name="M5 Owner",
            phone="01711009901",
            zone="bashundhara",
            address="Block A, Bashundhara",
            is_available=1,
            is_online=1,
            is_suspended=0,
            verification_status="VERIFIED",
            created_at=mech_db.now_iso(),
        )
        cls._ws_username = f"ws_m5_{uuid.uuid4().hex[:6]}"
        cls._adm_username = f"adm_m5_{uuid.uuid4().hex[:6]}"
        cls._password = "Password123!"
        pw_hash = mech_db.hash_password(cls._password)

        User.objects.create(
            name="M5 Workshop User",
            phone="01711009901",
            email=f"{cls._ws_username}@example.com",
            email_verified=1,
            username=cls._ws_username,
            password_hash=pw_hash,
            role="workshop",
            shop_id=cls._shop.id,
            created_at=mech_db.now_iso(),
        )
        User.objects.create(
            name="M5 Admin User",
            phone="01711009902",
            email=f"{cls._adm_username}@example.com",
            email_verified=1,
            username=cls._adm_username,
            password_hash=pw_hash,
            role="admin",
            created_at=mech_db.now_iso(),
        )

    @classmethod
    def tearDownClass(cls):
        conn = connections["default"]
        conn.settings_dict["NAME"] = cls._orig_dj_name
        if conn.connection is not None:
            conn.connection.close()
            conn.connection = None
        mech_db.DATA_DIR = cls._orig_data_dir
        mech_db.DB_PATH = cls._orig_db_path
        mech_db.USE_POSTGRES = cls._orig_use_pg
        cls._tmpdir.cleanup()
        super().tearDownClass()

    def setUp(self):
        _clear_rate_limits()
        _hot_cache_clear()

    def _login_client(self, username, ip="10.88.0.1"):
        client = Client()
        res = client.post(
            "/api/login",
            data=json.dumps({"username": username, "password": self._password}),
            content_type="application/json",
            REMOTE_ADDR=ip,
        )
        self.assertEqual(res.status_code, 200, res.content)
        return client

    def test_html_static_csp_scan_and_header(self):
        """Zero inline <script> or on* attributes in HTML; strict script-src CSP without unsafe-inline."""
        html_files = ("index.html", "login.html", "workshop.html", "admin.html")
        for fname in html_files:
            fpath = os.path.join(PUBLIC_DIR, fname)
            self.assertTrue(os.path.isfile(fpath), f"Missing HTML file: {fpath}")
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
            inline_scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", content, flags=re.IGNORECASE)
            inline_events = re.findall(r"\son[a-z]+\s*=", content, flags=re.IGNORECASE)
            self.assertEqual(inline_scripts, [], f"Inline <script> found in {fname}: {inline_scripts}")
            self.assertEqual(inline_events, [], f"Inline on* attribute found in {fname}: {inline_events}")

        self.assertIn("script-src 'self' https://accounts.google.com/gsi/client", CSP_HEADER)
        script_src_match = re.search(r"script-src\s+([^;]+)", CSP_HEADER)
        self.assertIsNotNone(script_src_match)
        script_src = script_src_match.group(1)
        self.assertNotIn("'unsafe-inline'", script_src)
        self.assertNotIn("'unsafe-eval'", script_src)

        resp = Client().get("/login")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get("Content-Security-Policy"), CSP_HEADER)

    def test_static_asset_delivery_gzip_etag_and_cache_control(self):
        """Static assets return gzip, encoding-aware ETag 304, and strict public/private/no-store Cache-Control."""
        client = Client()
        compressible_public_assets = [
            "/styles.css",
            "/app.js",
            "/i18n.js",
            "/i18n-bn.json",
            "/ui-components.js",
        ]
        binary_public_assets = [
            "/logo.jpg",
            "/hero-bay.webp",
        ]

        for path in compressible_public_assets:
            r_gz = client.get(path, HTTP_ACCEPT_ENCODING="gzip")
            self.assertEqual(r_gz.status_code, 200, path)
            self.assertEqual(r_gz.get("Content-Encoding"), "gzip", path)
            self.assertEqual(r_gz.get("Cache-Control"), "public, max-age=86400", path)
            etag_gz = r_gz.get("ETag")
            self.assertTrue(etag_gz, f"Missing ETag for {path}")

            r_plain = client.get(path, HTTP_ACCEPT_ENCODING="")
            self.assertEqual(r_plain.status_code, 200, path)
            self.assertNotEqual(r_plain.get("Content-Encoding"), "gzip", path)
            etag_plain = r_plain.get("ETag")
            self.assertTrue(etag_plain, f"Missing plain ETag for {path}")
            self.assertNotEqual(etag_gz, etag_plain, f"ETag must be encoding-aware for {path}")

            r_304 = client.get(path, HTTP_ACCEPT_ENCODING="gzip", HTTP_IF_NONE_MATCH=etag_gz)
            self.assertEqual(r_304.status_code, 304, path)

            # Plain ETag must not yield 304 when gzip is requested
            r_mismatch = client.get(path, HTTP_ACCEPT_ENCODING="gzip", HTTP_IF_NONE_MATCH=etag_plain)
            self.assertEqual(r_mismatch.status_code, 200, path)

        for path in binary_public_assets:
            r_bin = client.get(path, HTTP_ACCEPT_ENCODING="gzip")
            self.assertEqual(r_bin.status_code, 200, path)
            self.assertEqual(r_bin.get("Cache-Control"), "public, max-age=86400", path)
            etag_bin = r_bin.get("ETag")
            self.assertTrue(etag_bin, f"Missing ETag for {path}")
            r_304 = client.get(path, HTTP_ACCEPT_ENCODING="gzip", HTTP_IF_NONE_MATCH=etag_bin)
            self.assertEqual(r_304.status_code, 304, path)

        # Authenticated portal JS assets -> private, max-age=3600 + ETag 304
        ws_client = self._login_client(self._ws_username, ip="10.88.0.2")
        adm_client = self._login_client(self._adm_username, ip="10.88.0.3")

        self.assertIn(client.get("/workshop.js").status_code, (401, 403))
        self.assertEqual(client.get("/admin.js").status_code, 404)

        for auth_client, path in ((ws_client, "/workshop.js"), (adm_client, "/admin.js")):
            r_js = auth_client.get(path, HTTP_ACCEPT_ENCODING="gzip")
            self.assertEqual(r_js.status_code, 200, path)
            self.assertEqual(r_js.get("Content-Encoding"), "gzip", path)
            self.assertEqual(r_js.get("Cache-Control"), "private, max-age=3600", path)
            etag_js = r_js.get("ETag")
            self.assertTrue(etag_js, path)
            r_js_304 = auth_client.get(path, HTTP_ACCEPT_ENCODING="gzip", HTTP_IF_NONE_MATCH=etag_js)
            self.assertEqual(r_js_304.status_code, 304, path)

        # HTML shells & sw.js -> no-cache, no-store, must-revalidate
        no_store_checks = [
            (client, "/"),
            (client, "/login"),
            (ws_client, "/workshop"),
            (adm_client, ADMIN_PATH),
            (client, "/sw.js"),
        ]
        for c, path in no_store_checks:
            r_html = c.get(path, HTTP_ACCEPT_ENCODING="gzip")
            self.assertEqual(r_html.status_code, 200, path)
            self.assertEqual(r_html.get("Cache-Control"), "no-cache, no-store, must-revalidate", path)

    def test_backend_conditional_etag_304(self):
        """Conditional GET If-None-Match returns 304 Not Modified on primary catalog/portal APIs."""
        anon_client = Client()
        ws_client = self._login_client(self._ws_username, ip="10.88.0.4")
        adm_client = self._login_client(self._adm_username, ip="10.88.0.5")

        endpoints = [
            (anon_client, "/api/catalog"),
            (anon_client, "/api/reviews"),
            (ws_client, "/api/workshop/requests"),
            (adm_client, "/api/admin/bootstrap"),
        ]
        for c, path in endpoints:
            r1 = c.get(path, HTTP_ACCEPT_ENCODING="gzip")
            self.assertEqual(r1.status_code, 200, path)
            etag = r1.get("ETag")
            self.assertTrue(etag, f"Expected ETag header from {path}")

            r2 = c.get(path, HTTP_ACCEPT_ENCODING="gzip", HTTP_IF_NONE_MATCH=etag)
            self.assertEqual(r2.status_code, 304, f"Expected 304 Not Modified on {path}")
            self.assertEqual(
                (r2.get("ETag") or "").removeprefix("W/"),
                etag.removeprefix("W/"),
                path,
            )

    def test_localization_bn_dictionary_integrity(self):
        """public/i18n-bn.json is valid JSON, >800 keys, non-empty, and pure Bengali (no Latin letters)."""
        bn_path = os.path.join(PUBLIC_DIR, "i18n-bn.json")
        self.assertTrue(os.path.isfile(bn_path))
        with open(bn_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertIsInstance(data, dict)
        self.assertGreater(len(data), 800)

        empty_keys = [k for k, v in data.items() if not isinstance(v, str) or not v.strip()]
        self.assertEqual(empty_keys, [], f"Empty Bengali values found: {empty_keys[:10]}")

        mixed_latin = [(k, v) for k, v in data.items() if re.search(r"[A-Za-z]", v)]
        self.assertEqual(mixed_latin, [], f"Mixed English/Latin characters in Bengali values: {mixed_latin[:10]}")

    def test_zero_budget_route_preservation_and_performance_indexes(self):
        """/technician* returns 404 and 0002_performance_indexes exist in SQLite sqlite_master."""
        client = Client()
        for dead_path in ("/technician", "/technician.html", "/technician.js", "/api/technician", "/api/technician/jobs"):
            r = client.get(dead_path)
            self.assertEqual(r.status_code, 404, dead_path)

        expected_indexes = {
            "idx_ad_active",
            "idx_b_shop_status",
            "idx_comp_status",
            "idx_ms_status",
            "idx_notif_role_read",
            "idx_pay_status",
            "idx_sc_active_ord",
            "idx_u_email",
            "idx_wc_status",
            "idx_ws_status",
        }
        con = sqlite3.connect(mech_db.DB_PATH)
        try:
            existing_indexes = {
                row[0]
                for row in con.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
            }
        finally:
            con.close()
        missing = expected_indexes - existing_indexes
        self.assertEqual(missing, set(), f"Missing 0002_performance_indexes in sqlite_master: {missing}")

    def test_unpaid_closed_without_repair_blocks_second_booking_until_settled(self):
        """CLOSED_WITHOUT_REPAIR with PAYMENT_PENDING stays active/unpaid and blocks new bookings until PAID."""
        uname = f"cust_cwr_{uuid.uuid4().hex[:6]}"
        phone = f"01722{uuid.uuid4().int % 1000000:06d}"
        cust = User.objects.create(
            name="CWR Test Customer",
            phone=phone,
            email=f"{uname}@example.com",
            email_verified=1,
            username=uname,
            password_hash=mech_db.hash_password(self._password),
            role="customer",
            created_at=mech_db.now_iso(),
        )
        c_client = self._login_client(uname, ip="10.88.1.1")

        booking_payload = {
            "zone": "bashundhara",
            "service_mode": "home",
            "vehicle_type": "car",
            "vehicle_model": "Toyota Corolla",
            "address_text": "House 12, Road 4, Bashundhara",
            "selected_issues": [{"problem_id": "car-battery", "customer_description": "Dead battery"}],
            "bill_condition_accepted": True,
        }
        r1 = c_client.post("/api/bookings", data=json.dumps(booking_payload), content_type="application/json")
        self.assertEqual(r1.status_code, 201, r1.content)
        code1 = json.loads(r1.content)["booking"]["booking_code"]

        r_dec = c_client.post(
            f"/api/bookings/{code1}/decline-repair",
            data=json.dumps({"note": "Declined after inspection"}),
            content_type="application/json",
        )
        self.assertEqual(r_dec.status_code, 200, r_dec.content)
        b1 = json.loads(r_dec.content)["booking"]
        self.assertEqual(b1["status"], "CLOSED_WITHOUT_REPAIR")
        self.assertEqual(b1["payment_status"], "PAYMENT_PENDING")

        active_unpaid = orm_find_active_unpaid_booking(user_id=cust.id, phone=phone)
        self.assertIsNotNone(active_unpaid)
        self.assertEqual(active_unpaid["booking_code"], code1)

        r2 = c_client.post("/api/bookings", data=json.dumps(booking_payload), content_type="application/json")
        self.assertEqual(r2.status_code, 409, r2.content)
        self.assertEqual(json.loads(r2.content).get("active_booking_code"), code1)

        # Settle via assigned workshop confirm-payment
        Booking.objects.filter(booking_code=code1).update(assigned_shop_id=self._shop.id)
        ws_client = self._login_client(self._ws_username, ip="10.88.1.2")
        r_paid = ws_client.post(
            f"/api/workshop/bookings/{code1}/confirm-payment",
            data=json.dumps({"payment_method": "Cash"}),
            content_type="application/json",
        )
        self.assertEqual(r_paid.status_code, 200, r_paid.content)
        self.assertEqual(json.loads(r_paid.content)["booking"]["payment_status"], "PAID")

        self.assertIsNone(orm_find_active_unpaid_booking(user_id=cust.id, phone=phone))

        r3 = c_client.post("/api/bookings", data=json.dumps(booking_payload), content_type="application/json")
        self.assertEqual(r3.status_code, 201, r3.content)

    def test_serialize_bookings_batch_no_nameerror(self):
        """serialize_bookings_batch() runs cleanly with include_details=True and include_details='summary'."""
        uname = f"cust_ser_{uuid.uuid4().hex[:6]}"
        cust = User.objects.create(
            name="Serialize Customer",
            phone=f"01733{uuid.uuid4().int % 1000000:06d}",
            email=f"{uname}@example.com",
            email_verified=1,
            username=uname,
            password_hash=mech_db.hash_password(self._password),
            role="customer",
            created_at=mech_db.now_iso(),
        )
        b_code = f"MECH-SER-{uuid.uuid4().hex[:6].upper()}"
        b_obj = Booking.objects.create(
            user_id=cust.id,
            booking_code=b_code,
            tracking_secret="sec_ser_1234",
            customer_name="Serialize Customer",
            customer_phone=cust.phone,
            zone="bashundhara",
            service_mode="home",
            vehicle_type="car",
            vehicle_model="Toyota Axio",
            issue_category="Battery",
            address_text="Road 2, Bashundhara",
            visit_fee=400,
            assigned_shop_id=self._shop.id,
            status="IN_PROGRESS",
            repair_status="INSPECTION_IN_PROGRESS",
            payment_status="PAYMENT_PENDING",
            created_at=mech_db.now_iso(),
            updated_at=mech_db.now_iso(),
        )
        b_dict = Booking.objects.filter(id=b_obj.id).values().first()
        with mech_db.get_conn(readonly=True) as conn:
            for inc in (True, "summary"):
                res_cust = serialize_bookings_batch(
                    conn, [b_dict], viewer_role="customer", viewer_uid=cust.id, include_details=inc
                )
                self.assertEqual(len(res_cust), 1)
                self.assertEqual(res_cust[0]["booking_code"], b_code)
                self.assertIn("issues", res_cust[0])
                self.assertIn("quotation_versions", res_cust[0])
                self.assertIn("payments", res_cust[0])

                res_adm = serialize_bookings_batch(
                    conn, [b_dict], viewer_role="admin", include_details=inc
                )
                self.assertEqual(len(res_adm), 1)
                self.assertEqual(res_adm[0]["booking_code"], b_code)

    def test_workshop_requests_includes_payments_for_closed_without_repair_pending_verification(self):
        """GET /api/workshop/requests includes payments for CLOSED_WITHOUT_REPAIR + PAYMENT_VERIFICATION_PENDING."""
        uname = f"cust_wspay_{uuid.uuid4().hex[:6]}"
        cust = User.objects.create(
            name="WS Pay Customer",
            phone=f"01744{uuid.uuid4().int % 1000000:06d}",
            email=f"{uname}@example.com",
            email_verified=1,
            username=uname,
            password_hash=mech_db.hash_password(self._password),
            role="customer",
            created_at=mech_db.now_iso(),
        )
        b_code = f"MECH-WSP-{uuid.uuid4().hex[:6].upper()}"
        b_obj = Booking.objects.create(
            user_id=cust.id,
            booking_code=b_code,
            tracking_secret="sec_wsp_1234",
            customer_name="WS Pay Customer",
            customer_phone=cust.phone,
            zone="bashundhara",
            service_mode="home",
            vehicle_type="car",
            issue_category="Engine Check",
            address_text="Block B, Bashundhara",
            visit_fee=400,
            diagnosis_fee=300,
            assigned_shop_id=self._shop.id,
            status="CLOSED_WITHOUT_REPAIR",
            repair_status="CLOSED_WITHOUT_REPAIR",
            payment_status="PAYMENT_VERIFICATION_PENDING",
            created_at=mech_db.now_iso(),
            updated_at=mech_db.now_iso(),
        )
        Payment.objects.create(
            booking_id=b_obj.id,
            invoice_number=f"INV-{b_code}",
            payment_method="bKash_Manual",
            transaction_ref="TRX_CWR_700",
            amount=700,
            status="PAYMENT_VERIFICATION_PENDING",
            submitted_by_user_id=cust.id,
            created_at=mech_db.now_iso(),
        )
        ws_client = self._login_client(self._ws_username, ip="10.88.1.3")
        res = ws_client.get("/api/workshop/requests")
        self.assertEqual(res.status_code, 200, res.content)
        data = json.loads(res.content)
        job = next((j for j in data["active_jobs"] if j["booking_code"] == b_code), None)
        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "CLOSED_WITHOUT_REPAIR")
        self.assertEqual(job["payment_status"], "PAYMENT_VERIFICATION_PENDING")
        self.assertTrue(job.get("payments"), "Expected non-empty payments list for CLOSED_WITHOUT_REPAIR awaiting verification")
        self.assertEqual(job["payments"][0]["transaction_ref"], "TRX_CWR_700")
        self.assertEqual(int(job["payments"][0]["amount"]), 700)

    def test_etag_invalidation_cross_tenant_isolation_and_sqlite_pragmas(self):
        """Catalog ETag updates on write; cross-tenant/session CSRF & ws_req never leak; WAL & pragmas hold under concurrency."""
        # 1. /api/catalog ETag invalidates when catalog updates (no stale 304)
        anon_client = Client()
        r_cat1 = anon_client.get("/api/catalog", HTTP_ACCEPT_ENCODING="gzip")
        self.assertEqual(r_cat1.status_code, 200)
        etag1 = r_cat1.get("ETag")
        self.assertTrue(etag1)

        adm_client = self._login_client(self._adm_username, ip="10.88.1.4")
        new_price = 655
        r_patch = adm_client.patch(
            "/api/admin/catalog/car-battery",
            data=json.dumps({"price": new_price}),
            content_type="application/json",
        )
        self.assertEqual(r_patch.status_code, 200, r_patch.content)

        r_cat2 = anon_client.get("/api/catalog", HTTP_ACCEPT_ENCODING="gzip", HTTP_IF_NONE_MATCH=etag1)
        self.assertEqual(r_cat2.status_code, 200, "Catalog update must invalidate ETag (no stale 304)")
        etag2 = r_cat2.get("ETag")
        self.assertNotEqual(etag1, etag2)

        # 2. Cross-tenant & session CSRF isolation on GET / mech-boot and /api/workshop/requests
        cust_uname = f"cust_iso_{uuid.uuid4().hex[:6]}"
        cust = User.objects.create(
            name="Isolation Customer",
            phone=f"01755{uuid.uuid4().int % 1000000:06d}",
            email=f"{cust_uname}@example.com",
            email_verified=1,
            username=cust_uname,
            password_hash=mech_db.hash_password(self._password),
            role="customer",
            created_at=mech_db.now_iso(),
        )
        c_client = self._login_client(cust_uname, ip="10.88.1.5")

        def _extract_boot(resp):
            self.assertEqual(resp.status_code, 200)
            m = re.search(r'<meta name="mech-boot" content="([^"]+)"', resp.content.decode("utf-8"))
            self.assertIsNotNone(m, "Missing mech-boot meta tag on GET /")
            return json.loads(html_mod.unescape(m.group(1)))

        boot_anon1 = _extract_boot(Client().get("/"))
        boot_anon2 = _extract_boot(Client().get("/"))
        boot_cust = _extract_boot(c_client.get("/"))

        self.assertFalse(boot_anon1["me"]["authenticated"])
        self.assertIsNone(boot_anon1["me"].get("user"))
        self.assertFalse(boot_anon2["me"]["authenticated"])
        self.assertTrue(boot_cust["me"]["authenticated"])
        self.assertEqual(boot_cust["me"]["user"]["id"], cust.id)
        self.assertNotEqual(boot_anon1["me"]["csrf_token"], boot_anon2["me"]["csrf_token"])
        self.assertNotEqual(boot_cust["me"]["csrf_token"], boot_anon1["me"]["csrf_token"])

        # Two separate workshops never share ws_req payloads or csrf_token
        shop2 = PartnerShop.objects.create(
            shop_name="M5 Isolated Shop 2",
            owner_name="Owner 2",
            phone=f"01766{uuid.uuid4().int % 1000000:06d}",
            zone="dhanmondi",
            address="Road 7, Dhanmondi",
            is_available=1,
            is_online=1,
            is_suspended=0,
            verification_status="VERIFIED",
            created_at=mech_db.now_iso(),
        )
        ws2_uname = f"ws2_iso_{uuid.uuid4().hex[:6]}"
        User.objects.create(
            name="WS2 User",
            phone=shop2.phone,
            email=f"{ws2_uname}@example.com",
            email_verified=1,
            username=ws2_uname,
            password_hash=mech_db.hash_password(self._password),
            role="workshop",
            shop_id=shop2.id,
            created_at=mech_db.now_iso(),
        )
        priv_code = f"MECH-PRIV-{uuid.uuid4().hex[:6].upper()}"
        Booking.objects.create(
            user_id=cust.id,
            booking_code=priv_code,
            tracking_secret="sec_priv",
            customer_name="Isolation Customer",
            customer_phone=cust.phone,
            zone="bashundhara",
            service_mode="home",
            vehicle_type="car",
            issue_category="Brakes",
            address_text="Block C, Bashundhara",
            assigned_shop_id=self._shop.id,
            status="ACCEPTED",
            repair_status="ACCEPTED",
            payment_status="PAYMENT_PENDING",
            created_at=mech_db.now_iso(),
            updated_at=mech_db.now_iso(),
        )
        ws1_client = self._login_client(self._ws_username, ip="10.88.1.6")
        ws2_client = self._login_client(ws2_uname, ip="10.88.1.7")
        d_ws1 = json.loads(ws1_client.get("/api/workshop/requests").content)
        d_ws2 = json.loads(ws2_client.get("/api/workshop/requests").content)

        self.assertEqual(d_ws1["shop"]["id"], self._shop.id)
        self.assertEqual(d_ws2["shop"]["id"], shop2.id)
        self.assertNotEqual(d_ws1["csrf_token"], d_ws2["csrf_token"])
        self.assertTrue(any(j["booking_code"] == priv_code for j in d_ws1["active_jobs"]))
        self.assertFalse(any(j["booking_code"] == priv_code for j in d_ws2["active_jobs"]))

        # 3. PRAGMA journal_mode, synchronous, temp_store & concurrent get_conn() reads/writes
        with mech_db.get_conn() as c:
            self.assertEqual(str(c.execute("PRAGMA journal_mode").fetchone()[0]).lower(), "wal")
            self.assertEqual(int(c.execute("PRAGMA synchronous").fetchone()[0]), 1)
            self.assertEqual(int(c.execute("PRAGMA temp_store").fetchone()[0]), 2)

        with connections["default"].cursor() as cur:
            cur.execute("PRAGMA synchronous")
            self.assertEqual(int(cur.fetchone()[0]), 1)
            cur.execute("PRAGMA temp_store")
            self.assertEqual(int(cur.fetchone()[0]), 2)

        def _concurrent_rw(worker_id):
            for step in range(8):
                with mech_db.get_conn() as wc:
                    wc.execute(
                        "INSERT INTO platform_settings (key, value_json, updated_at) VALUES (?, ?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                        (f"m5_conc_{worker_id}_{step}", json.dumps({"w": worker_id, "s": step}), mech_db.now_iso()),
                    )
                with mech_db.get_conn(readonly=True) as rc:
                    rc.execute("SELECT COUNT(*) FROM platform_settings").fetchone()
            return True

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(_concurrent_rw, idx) for idx in range(6)]
            self.assertTrue(all(f.result(timeout=15) for f in futures))

    def test_bilingual_csp_and_zero_paid_cdn_edge_probes(self):
        """Public assets have zero inline scripts/handlers, zero paid external CDNs, and admin.js includes platinum."""
        allowed_external_hosts = {
            "fonts.googleapis.com",
            "fonts.gstatic.com",
            "accounts.google.com",
            "wa.me",
            "www.openstreetmap.org",
        }
        probed_files = (
            "styles.css",
            "app.js",
            "workshop.js",
            "admin.js",
            "i18n.js",
            "i18n-bn.json",
            "index.html",
            "login.html",
            "workshop.html",
            "admin.html",
        )
        for fname in probed_files:
            fpath = os.path.join(PUBLIC_DIR, fname)
            self.assertTrue(os.path.isfile(fpath), f"Missing public file: {fname}")
            with open(fpath, "r", encoding="utf-8") as f:
                txt = f.read()
            urls = set(re.findall(r"https?://([^/\"'`\s<>)]+)", txt))
            disallowed = {u for u in urls if u not in allowed_external_hosts}
            self.assertEqual(disallowed, set(), f"Unexpected external URL/CDN in {fname}: {disallowed}")

            if fname.endswith(".js"):
                tag_on = re.findall(r"<[a-zA-Z][^>]*\bon[a-z]{2,}\s*=", txt, re.I)
                script_tags = re.findall(r"<script\b", txt, re.I)
                self.assertEqual(tag_on, [], f"HTML inline on* handler found in JS {fname}: {tag_on}")
                self.assertEqual(script_tags, [], f"<script> tag found in JS {fname}")

        with open(os.path.join(PUBLIC_DIR, "admin.js"), "r", encoding="utf-8") as f:
            admin_js = f.read()
        rc_match = re.search(r"function renderCustomers\(main\)\{([\s\S]*?)\n\}", admin_js)
        self.assertIsNotNone(rc_match, "renderCustomers() not found in public/admin.js")
        self.assertIn("platinum", rc_match.group(1))

