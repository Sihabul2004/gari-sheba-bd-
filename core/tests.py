import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid

from django.apps import apps
from django.core.management import call_command
from django.test import SimpleTestCase

os.environ.setdefault("MECH_SKIP_DOTENV", "1")

import core.db as mech_db


class Phase1ModelsMigrationTests(SimpleTestCase):
    """Phase 1 tests: 33 Django-managed models, zero migration drift, and --fake-initial on a DB copy."""

    @staticmethod
    def _run_manage(args, data_dir):
        env = os.environ.copy()
        env["MECH_SKIP_DOTENV"] = "1"
        env["DATA_DIR"] = data_dir
        return subprocess.run(
            [sys.executable, os.path.join(mech_db.BASE_DIR, "manage.py"), *args],
            cwd=mech_db.BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_1_all_33_tables_are_django_managed_with_zero_drift(self):
        core_models = list(apps.get_app_config("core").get_models())
        self.assertEqual(len(core_models), 33)
        unmanaged = [m.__name__ for m in core_models if not m._meta.managed]
        self.assertEqual(unmanaged, [], f"Expected all models managed=True, found unmanaged: {unmanaged}")

        tmp = tempfile.mkdtemp(prefix="mech_p1_drift_")
        try:
            proc = self._run_manage(["makemigrations", "--check", "--dry-run"], tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_2_fresh_migrate_creates_all_tables(self):
        tmp = tempfile.mkdtemp(prefix="mech_p1_fresh_")
        try:
            proc = self._run_manage(["migrate", "--noinput"], tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            db_file = os.path.join(tmp, "data.db")
            self.assertTrue(os.path.exists(db_file))
            con = sqlite3.connect(db_file)
            try:
                tables = {
                    r[0]
                    for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
            finally:
                con.close()
            expected_tables = {m._meta.db_table for m in apps.get_app_config("core").get_models()}
            self.assertTrue(expected_tables.issubset(tables), f"Missing tables: {expected_tables - tables}")
            self.assertIn("django_migrations", tables)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_3_fake_initial_on_existing_db_copy_preserves_data_and_orm_reads(self):
        src_dir = tempfile.mkdtemp(prefix="mech_p1_src_")
        copy_dir = tempfile.mkdtemp(prefix="mech_p1_copy_")
        orig_data_dir = mech_db.DATA_DIR
        orig_db_path = mech_db.DB_PATH
        orig_use_pg = mech_db.USE_POSTGRES
        try:
            # 1) Create a legacy SQLite DB initialized via init_db() with real sample rows
            mech_db.DATA_DIR = src_dir
            mech_db.DB_PATH = os.path.join(src_dir, "data.db")
            mech_db.USE_POSTGRES = False
            mech_db.init_db()

            sample_phone = "01799000123"
            sample_code = f"MECH-TEST-{uuid.uuid4().hex[:6].upper()}"
            with mech_db.get_conn() as conn:
                u_cur = conn.execute(
                    "INSERT INTO users (name, phone, username, role, password_hash, created_at) VALUES (?, ?, ?, 'customer', 'x', ?)",
                    ("Copy User", sample_phone, f"copy_{uuid.uuid4().hex[:6]}", mech_db.now_iso()),
                )
                uid = u_cur.lastrowid
                s_cur = conn.execute(
                    "INSERT INTO partner_shops (shop_name, owner_name, phone, zone, address, created_at) VALUES (?, ?, ?, 'bashundhara', 'Road 1', ?)",
                    ("Copy Garage", "Owner", "01788000123", mech_db.now_iso()),
                )
                sid = s_cur.lastrowid
                conn.execute(
                    "INSERT INTO vehicle_profiles (user_id, vehicle_type, brand_model, created_at) VALUES (?, 'car', 'Toyota Premio', ?)",
                    (uid, mech_db.now_iso()),
                )
                conn.execute(
                    """
                    INSERT INTO bookings (user_id, booking_code, customer_name, customer_phone, zone, service_mode, vehicle_type, issue_category, address_text, assigned_shop_id, created_at, updated_at)
                    VALUES (?, ?, 'Copy User', ?, 'bashundhara', 'sos', 'car', 'Battery', 'Block C', ?, ?, ?)
                    """,
                    (uid, sample_code, sample_phone, sid, mech_db.now_iso(), mech_db.now_iso()),
                )

            # 2) Copy the DB file cleanly into an isolated copy directory and run migrate --fake-initial
            shutil.copy2(os.path.join(src_dir, "data.db"), os.path.join(copy_dir, "data.db"))
            proc = self._run_manage(["migrate", "--fake-initial", "--verbosity=2"], copy_dir)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Applying core.0001_initial... FAKED", proc.stdout)

            # 3) Verify via subprocess ORM reads against the migrated copy that existing rows & FK joins work intact
            py_check = (
                "from core.models import User, PartnerShop, VehicleProfile, Booking; "
                f"b = Booking.objects.select_related('assigned_shop').get(booking_code={sample_code!r}); "
                "assert b.customer_name == 'Copy User', f'name={b.customer_name!r}'; "
                "assert b.assigned_shop is not None and b.assigned_shop.shop_name == 'Copy Garage', f'shop={b.assigned_shop!r}'; "
                f"v = VehicleProfile.objects.select_related('user').get(user_id={uid}); "
                "assert v.user.name == 'Copy User', f'vuser={v.user.name!r}'; "
                "print('ORM_OK')"
            )
            env = os.environ.copy()
            env["MECH_SKIP_DOTENV"] = "1"
            env["DATA_DIR"] = copy_dir
            orm_proc = subprocess.run(
                [sys.executable, os.path.join(mech_db.BASE_DIR, "manage.py"), "shell", "-c", py_check],
                cwd=mech_db.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(orm_proc.returncode, 0, orm_proc.stdout + orm_proc.stderr)
            self.assertIn("ORM_OK", orm_proc.stdout)
        finally:
            mech_db.DATA_DIR = orig_data_dir
            mech_db.DB_PATH = orig_db_path
            mech_db.USE_POSTGRES = orig_use_pg
            shutil.rmtree(src_dir, ignore_errors=True)
            shutil.rmtree(copy_dir, ignore_errors=True)
