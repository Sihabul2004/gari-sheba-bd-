import contextlib
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", BASE_DIR)
UPLOADS_DIR = os.path.join(DATA_DIR, "uploads")
DB_PATH = os.path.join(DATA_DIR, "data.db")

ZONE_COORDS = {
    "bashundhara": (23.8223, 90.4257),
    "dhanmondi": (23.7461, 90.3742),
}

DEFAULT_VISIT_FEES = {
    "home": {"car": 400, "bike": 250},
    "roadside": {"car": 600, "bike": 350},
    "in_workshop": {"car": 0, "bike": 0},
}

DEFAULT_MEMBERSHIP_PLANS = {
    "free": {
        "id": "free",
        "name": "Basic (Free)",
        "price": 0,
        "period": "Forever",
        "discount_pct": 0,
        "free_visits": 0,
        "warranty_days": 3,
        "perks": [
            "Standard visit & repair fees",
            "3-day workmanship warranty",
            "4-digit OTP completion safety",
        ],
    },
    "silver": {
        "id": "silver",
        "name": "Mech Silver Rider",
        "price": 299,
        "period": "month",
        "discount_pct": 10,
        "free_visits": 1,
        "warranty_days": 7,
        "perks": [
            "10% off service & labor charges",
            "1 free Home/SOS visit fee per month",
            "7-day workmanship warranty",
        ],
    },
    "gold": {
        "id": "gold",
        "name": "Mech Gold Care",
        "price": 699,
        "period": "month",
        "discount_pct": 20,
        "free_visits": 3,
        "warranty_days": 14,
        "perks": [
            "20% off service & labor charges",
            "3 free Home/SOS visit fees per month",
            "14-day extended workmanship warranty",
        ],
    },
}

DEFAULT_SERVICE_CATALOG = [
    ("bike-puncture", "bike", "Bike Service", "Flat Tire / Puncture Repair", "বাইক চাকা পাংচার ও টিউব/টিউবলেস রিপেয়ার", "Tubeless mushroom plug or tube patch, valve check, and portable air pressure refill.", "টিউবলেস প্লাগ বা টিউব প্যাচ, ভালভ চেক এবং সঠিক এয়ার প্রেসার রিফিল।", 250, 1, "Most Taken", "#ea580c", "tire", 3, 1),
    ("bike-battery", "bike", "Bike Service", "Dead Battery / Self-Start Fix", "বাইক ব্যাটারি ডাউন ও সেলফ-স্টার্ট সমস্যা", "Jumpstart, terminal cleaning, voltage & charging coil check for bikes & scooters.", "জাম্পস্টার্ট, টার্মিনাল পরিষ্কার ও ব্যাটারি চার্জিং ভোল্টেজ পরীক্ষা।", 300, 1, "Most Taken", "#0284c7", "battery", 3, 1),
    ("bike-chain", "bike", "Bike Service", "Chain Sprocket Tune & Lube", "চেইন স্প্রকেট অ্যাডজাস্টমেন্ট ও লুব্রিকেশন", "Chain slack tensioning, sprocket wear check, cleaning, and heavy-duty chain lube.", "চেইন টাইট করা, স্প্রকেট যাচাই, ক্লিনিং এবং হেভি-ডিউটি চেইন লুব।", 200, 0, "Quick Fix", "#0f766e", "chain", 3, 0),
    ("bike-clutch", "bike", "Bike Service", "Clutch Cable & Free-Play Fix", "বাইক ক্লাচ ক্যাবল পরিবর্তন ও ফ্রি-প্লে সেটিং", "Snapped or sticky clutch cable replacement, lever lubrication, and smooth gear shifting check.", "ছেঁড়া বা শক্ত ক্লাচ ক্যাবল পরিবর্তন, লিভার লুব ও গিয়ার শিফট সেটিং।", 350, 1, "Popular", "#7c3aed", "clutch", 7, 1),
    ("bike-brake", "bike", "Bike Service", "Brake Pad & Disc Servicing", "ব্রেক প্যাড, সু ও ডিস্ক ব্রেক সার্ভিসিং", "Front/rear brake pad inspection, caliper cleaning, drum adjustment, and brake fluid top-up.", "ডিস্ক বা ড্রাম ব্রেক ক্লিনিং, অ্যাডজাস্টমেন্ট এবং ব্রেক অয়েল পরীক্ষা।", 400, 0, "Safety", "#dc2626", "brake", 7, 1),
    ("bike-oil", "bike", "Bike Service", "Engine Oil & Filter Change", "ইঞ্জিন অয়েল ও অয়েল ফিল্টার পরিবর্তন", "Full oil drain, strainer/filter cleaning, and fresh synthetic or mineral oil service.", "পুরনো অয়েল ড্রেন, ফিল্টার পরিষ্কার ও নতুন ইঞ্জিন অয়েল রিফিল (পার্টস আলাদা)।", 450, 0, "Maintenance", "#b45309", "oil", 3, 0),
    ("bike-spark", "bike", "Bike Service", "Engine Won't Start / Spark Plug", "ইঞ্জিন স্টার্ট নিচ্ছে না / স্পার্ক প্লাগ", "Ignition coil test, spark plug cleaning/replacement, and fuel line diagnostics.", "ইগনিশন ও স্পার্ক প্লাগ চেক, প্লাগ পরিষ্কার বা পরিবর্তন এবং ফুয়েল লাইন পরীক্ষা।", 320, 0, "Diagnostics", "#0369a1", "engine", 5, 1),
    ("bike-master", "bike", "Bike Service", "Full Bike Master Tune-Up", "বাইক কমপ্লিট মাস্টার সার্ভিসিং", "Complete 18-point workshop checkup: carburetor/FI cleaning, air filter, brakes, chain & wiring.", "কার্বুরেটর/এফআই ক্লিনিং, এয়ার ফিল্টার, ব্রেক, চেইন ও ইলেকট্রিক্যাল চেকআপ।", 950, 0, "In Workshop", "#232d3b", "wrench", 7, 1),
    ("car-battery", "car", "Car Service", "Car Dead Battery / Jumpstart", "কার ব্যাটারি ডাউন ও জাম্পস্টার্ট", "Heavy-duty jumpstart cables, alternator output test, and terminal corrosion cleanup.", "হাই-অ্যাম্প জাম্পস্টার্ট, অল্টারনেটর চার্জিং টেস্ট ও টার্মিনাল ক্লিনিং।", 500, 1, "Most Taken", "#0284c7", "battery", 3, 1),
    ("car-tire", "car", "Car Service", "Flat Tire / Stepney Swap & Patch", "গাড়ির চাকা পরিবর্তন ও পাংচার রিপেয়ার", "Hydraulic jack stepney replacement or on-spot tubeless repair & PSI balancing.", "হাইড্রোলিক জ্যাক দিয়ে স্টেপনি লাগানো অথবা স্পটেই পাংচার সারানো।", 450, 1, "Most Taken", "#ea580c", "tire", 3, 1),
    ("car-clutch", "car", "Car Service", "Clutch Cable / Free-Play & Jerking", "কার ক্লাচ ক্যাবল, ফ্রি-প্লে ও জার্কিং সমাধান", "Clutch pedal free-play calibration, cable/cylinder check, and pressure plate diagnosis.", "ক্লাচ প্যাডেল ফ্রি-প্লে সেটিং, ক্যাবল বা মাস্টার সিলিন্ডার ও প্রেসার প্লেট চেক।", 850, 1, "Most Taken", "#7c3aed", "clutch", 7, 1),
    ("car-overheat", "car", "Car Service", "Engine Overheating & Coolant Fix", "ইঞ্জিন ওভারহিটিং ও রেডিয়েটর কুল্যান্ট চেক", "Radiator hose leak check, thermostat & fan inspection, and coolant air-bleeding.", "রেডিয়েটর লিক, ফ্যান ও থার্মোস্ট্যাট পরীক্ষা এবং কুল্যান্ট রিফিল।", 900, 0, "Emergency", "#dc2626", "coolant", 7, 1),
    ("car-brake", "car", "Car Service", "Brake Pad, Rotor & ABS Check", "কার ব্রেক প্যাড, ডিস্ক ও ব্রেক ফ্লুইড সার্ভিস", "Front/rear brake pad servicing, caliper pin greasing, and brake oil bleeding.", "চার চাকার ব্রেক প্যাড চেক, ক্যালিপার গ্রীজিং ও ব্রেক অয়েল ব্লিডিং।", 1100, 0, "Safety", "#b91c1c", "brake", 7, 1),
    ("car-ac", "car", "Car Service", "Car AC Cooling & Gas Refill", "কার এসি কুলিং চেক ও গ্যাস রিফিল", "AC compressor pressure test, cabin filter cleaning, condenser wash & R134a gas check.", "এসি কম্প্রেসর প্রেসার চেক, কেবিন ফিল্টার ক্লিনিং ও গ্যাস পরীক্ষা।", 1200, 1, "Most Taken", "#0d9488", "ac", 7, 1),
    ("car-engine", "car", "Car Service", "Car Won't Start / OBD Scan", "গাড়ি স্টার্ট সমস্যা ও ইঞ্জিন ডায়াগনস্টিকস", "Starter motor, fuel pump relay, ignition coil & computer OBD-II error scanning.", "স্টার্টার মোটর, ফুয়েল পাম্প, ইগনিশন ও কম্পিউটার OBD স্ক্যানিং।", 750, 0, "Diagnostics", "#0369a1", "engine", 7, 1),
    ("car-tuneup", "car", "Car Service", "Periodic Car Tune-Up & Oil Service", "সম্পূর্ণ কার টিউন-আপ ও অয়েল সার্ভিস", "Engine oil + filter change, spark plug & throttle body clean, suspension & fluid top-up.", "ইঞ্জিন অয়েল ও ফিল্টার পরিবর্তন, থ্রটল বডি ক্লিনিং ও সাসপেনশন চেক।", 1500, 0, "In Workshop", "#232d3b", "wrench", 7, 1),
]

LEGACY_STATUS_MAP = {
    "pending": "REQUESTED",
    "confirmed": "ACCEPTED",
    "dispatched": "EN_ROUTE",
    "quote_pending": "QUOTE_PENDING_CUSTOMER",
    "quote_approved": "QUOTE_APPROVED",
    "in_shop": "REPAIR_IN_PROGRESS",
    "completed": "COMPLETED",
    "cancelled": "CANCELLED",
}


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def hash_password(password):
    """Hash a password with scrypt and a random 16-byte salt."""
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt}${dk.hex()}"


def verify_password(password, stored_hash):
    """Verify password against scrypt hash (or legacy plaintext during migration)."""
    if not password or not stored_hash:
        return False
    if stored_hash.startswith("scrypt$"):
        parts = stored_hash.split("$")
        if len(parts) != 3:
            return False
        _, salt, expected_hex = parts
        dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1, dklen=32)
        return hmac.compare_digest(dk.hex(), expected_hex)
    return hmac.compare_digest(password, stored_hash)


def normalize_phone(phone):
    return re.sub(r"\D", "", str(phone or ""))[-10:]


@contextlib.contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ensure_columns(conn, table_name, columns):
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
    for col_name, col_def in columns:
        if col_name not in existing:
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")


def get_setting(conn, key, default_val):
    row = conn.execute("SELECT value_json FROM platform_settings WHERE key = ?", (key,)).fetchone()
    if not row:
        return default_val
    try:
        return json.loads(row["value_json"])
    except Exception:
        return default_val


def set_setting(conn, key, val):
    conn.execute(
        "INSERT INTO platform_settings (key, value_json, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at",
        (key, json.dumps(val, ensure_ascii=False), now_iso()),
    )


def log_audit(conn, actor_user_id, actor_role, actor_name, action, target_type, target_id, details=""):
    conn.execute(
        """
        INSERT INTO audit_logs (actor_user_id, actor_role, actor_name, action, target_type, target_id, details, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (actor_user_id, actor_role, actor_name or actor_role, action, target_type, str(target_id), str(details), now_iso()),
    )


def init_db():
    os.makedirs(UPLOADS_DIR, exist_ok=True)
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS platform_settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                email TEXT DEFAULT '',
                google_sub TEXT DEFAULT '',
                avatar_url TEXT DEFAULT '',
                default_zone TEXT DEFAULT 'bashundhara',
                default_address TEXT DEFAULT '',
                default_landmark TEXT DEFAULT '',
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL DEFAULT '',
                role TEXT NOT NULL DEFAULT 'customer',
                shop_id INTEGER,
                membership_plan TEXT NOT NULL DEFAULT 'free',
                membership_since TEXT DEFAULT '',
                membership_expires_at TEXT DEFAULT '',
                is_suspended INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER,
                role TEXT NOT NULL,
                shop_id INTEGER,
                technician_id INTEGER,
                username TEXT NOT NULL,
                csrf_token TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS login_attempts (
                ip_key TEXT PRIMARY KEY,
                attempts INTEGER NOT NULL DEFAULT 0,
                locked_until TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS vehicle_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                vehicle_type TEXT NOT NULL,
                brand_model TEXT NOT NULL,
                plate_number TEXT DEFAULT '',
                year TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS partner_shops (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shop_name TEXT NOT NULL,
                owner_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                zone TEXT NOT NULL,
                address TEXT NOT NULL,
                supports_car INTEGER NOT NULL DEFAULT 1,
                supports_bike INTEGER NOT NULL DEFAULT 1,
                services_json TEXT DEFAULT '[]',
                is_available INTEGER NOT NULL DEFAULT 1,
                is_online INTEGER NOT NULL DEFAULT 0,
                is_suspended INTEGER NOT NULL DEFAULT 0,
                verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED',
                verification_doc_note TEXT DEFAULT '',
                payout_account TEXT DEFAULT '',
                lat REAL DEFAULT 23.8103,
                lng REAL DEFAULT 90.4125,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS technician_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER UNIQUE,
                shop_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                photo_path TEXT DEFAULT '',
                vehicle_types TEXT NOT NULL DEFAULT 'car,bike',
                skills TEXT DEFAULT '',
                experience_years INTEGER NOT NULL DEFAULT 1,
                verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED',
                is_active INTEGER NOT NULL DEFAULT 1,
                completed_jobs INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (shop_id) REFERENCES partner_shops(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS service_catalog (
                id TEXT PRIMARY KEY,
                vehicle TEXT NOT NULL,
                category_label TEXT NOT NULL,
                title TEXT NOT NULL,
                title_bn TEXT NOT NULL,
                description TEXT NOT NULL,
                description_bn TEXT NOT NULL,
                price INTEGER NOT NULL,
                featured INTEGER NOT NULL DEFAULT 0,
                tag TEXT DEFAULT '',
                accent TEXT DEFAULT '#d95b26',
                icon TEXT DEFAULT 'wrench',
                warranty_days INTEGER NOT NULL DEFAULT 3,
                photos_required INTEGER NOT NULL DEFAULT 1,
                is_active INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                vehicle_profile_id INTEGER,
                service_id TEXT DEFAULT '',
                booking_code TEXT NOT NULL UNIQUE,
                tracking_secret TEXT DEFAULT '',
                completion_code TEXT NOT NULL,
                otp_attempts INTEGER NOT NULL DEFAULT 0,
                otp_verified INTEGER NOT NULL DEFAULT 0,
                customer_name TEXT NOT NULL,
                customer_phone TEXT NOT NULL,
                zone TEXT NOT NULL,
                service_mode TEXT NOT NULL,
                vehicle_type TEXT NOT NULL,
                vehicle_model TEXT DEFAULT '',
                issue_category TEXT NOT NULL,
                issue_notes TEXT DEFAULT '',
                inspection_findings TEXT DEFAULT '',
                additional_problems TEXT DEFAULT '',
                address_text TEXT NOT NULL,
                landmark TEXT DEFAULT '',
                lat REAL,
                lng REAL,
                scheduled_date TEXT DEFAULT '',
                scheduled_slot TEXT DEFAULT '',
                photo_path TEXT DEFAULT '',
                before_photo_path TEXT DEFAULT '',
                after_photo_path TEXT DEFAULT '',
                current_quote_version INTEGER NOT NULL DEFAULT 1,
                visit_fee INTEGER NOT NULL DEFAULT 0,
                service_issue_price INTEGER NOT NULL DEFAULT 0,
                parts_cost INTEGER NOT NULL DEFAULT 0,
                labor_cost INTEGER NOT NULL DEFAULT 0,
                inspection_charge INTEGER NOT NULL DEFAULT 0,
                other_charges INTEGER NOT NULL DEFAULT 0,
                voucher_code TEXT DEFAULT '',
                voucher_discount INTEGER NOT NULL DEFAULT 0,
                membership_discount INTEGER NOT NULL DEFAULT 0,
                membership_free_visit_used INTEGER NOT NULL DEFAULT 0,
                platform_commission INTEGER NOT NULL DEFAULT 0,
                quote_note TEXT DEFAULT '',
                quote_status TEXT NOT NULL DEFAULT 'ESTIMATE',
                bill_condition_accepted INTEGER NOT NULL DEFAULT 0,
                escalated_to_shop INTEGER NOT NULL DEFAULT 0,
                payment_method TEXT NOT NULL DEFAULT 'bKash_Manual',
                payment_status TEXT NOT NULL DEFAULT 'UNPAID',
                shop_payout_status TEXT NOT NULL DEFAULT 'PENDING',
                assigned_shop_id INTEGER,
                assigned_technician_id INTEGER,
                assigned_mechanic_name TEXT DEFAULT '',
                invoice_number TEXT DEFAULT '',
                warranty_days INTEGER NOT NULL DEFAULT 3,
                warranty_expires_at TEXT DEFAULT '',
                warranty_terms TEXT DEFAULT '',
                rating_score INTEGER,
                rating_comment TEXT DEFAULT '',
                rated_at TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'REQUESTED',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (assigned_shop_id) REFERENCES partner_shops(id)
            );

            CREATE TABLE IF NOT EXISTS booking_status_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL,
                from_status TEXT DEFAULT '',
                to_status TEXT NOT NULL,
                changed_by_user_id INTEGER,
                changed_by_role TEXT NOT NULL,
                changed_by_name TEXT DEFAULT '',
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS quotation_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL,
                version_num INTEGER NOT NULL,
                previous_total INTEGER NOT NULL DEFAULT 0,
                visit_fee INTEGER NOT NULL DEFAULT 0,
                parts_cost INTEGER NOT NULL DEFAULT 0,
                labor_cost INTEGER NOT NULL DEFAULT 0,
                inspection_charge INTEGER NOT NULL DEFAULT 0,
                other_charges INTEGER NOT NULL DEFAULT 0,
                membership_discount INTEGER NOT NULL DEFAULT 0,
                voucher_discount INTEGER NOT NULL DEFAULT 0,
                new_total INTEGER NOT NULL DEFAULT 0,
                reason TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'ESTIMATE',
                created_by_user_id INTEGER,
                created_by_role TEXT NOT NULL,
                created_by_name TEXT DEFAULT '',
                customer_action_by INTEGER,
                customer_action_at TEXT DEFAULT '',
                customer_note TEXT DEFAULT '',
                customer_consent_accepted INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS quotation_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quotation_version_id INTEGER NOT NULL,
                item_type TEXT NOT NULL,
                description TEXT NOT NULL,
                amount INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (quotation_version_id) REFERENCES quotation_versions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS work_photos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL,
                photo_type TEXT NOT NULL,
                file_path TEXT NOT NULL,
                uploaded_by_user_id INTEGER,
                uploaded_by_role TEXT NOT NULL,
                caption TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL,
                invoice_number TEXT NOT NULL,
                payment_method TEXT NOT NULL,
                transaction_ref TEXT DEFAULT '',
                amount INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING_VERIFICATION',
                submitted_by_user_id INTEGER,
                verified_by_admin_id INTEGER,
                verification_note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                verified_at TEXT DEFAULT '',
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS refunds (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                payment_id INTEGER,
                booking_id INTEGER NOT NULL,
                amount INTEGER NOT NULL,
                reason TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'REFUND_PENDING',
                processed_by_admin_id INTEGER,
                created_at TEXT NOT NULL,
                processed_at TEXT DEFAULT '',
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS workshop_settlements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL UNIQUE,
                shop_id INTEGER NOT NULL,
                gross_amount INTEGER NOT NULL DEFAULT 0,
                platform_commission INTEGER NOT NULL DEFAULT 0,
                net_shop_payout INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'PENDING',
                payout_reference TEXT DEFAULT '',
                settled_by_admin_id INTEGER,
                settled_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE,
                FOREIGN KEY (shop_id) REFERENCES partner_shops(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS complaints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL,
                user_id INTEGER,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'OPEN',
                admin_resolution TEXT DEFAULT '',
                resolved_by_admin_id INTEGER,
                created_at TEXT NOT NULL,
                resolved_at TEXT DEFAULT '',
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS warranty_claims (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL,
                user_id INTEGER,
                issue_description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'SUBMITTED',
                admin_note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                resolved_at TEXT DEFAULT '',
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS ads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                badge TEXT NOT NULL DEFAULT 'PROMO',
                title TEXT NOT NULL,
                subtitle TEXT NOT NULL,
                cta_text TEXT NOT NULL DEFAULT 'Book Now',
                target_filter TEXT NOT NULL DEFAULT 'all',
                bg_style TEXT NOT NULL DEFAULT 'orange',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS vouchers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                discount_type TEXT NOT NULL DEFAULT 'flat',
                discount_value INTEGER NOT NULL DEFAULT 0,
                max_discount INTEGER NOT NULL DEFAULT 0,
                usage_limit INTEGER NOT NULL DEFAULT 0,
                per_user_limit INTEGER NOT NULL DEFAULT 1,
                used_count INTEGER NOT NULL DEFAULT 0,
                min_bill INTEGER NOT NULL DEFAULT 0,
                expires_at TEXT DEFAULT '',
                description TEXT DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS voucher_redemptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                voucher_id INTEGER NOT NULL,
                user_id INTEGER,
                phone_norm TEXT DEFAULT '',
                booking_id INTEGER NOT NULL,
                discount_applied INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (voucher_id) REFERENCES vouchers(id) ON DELETE CASCADE,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor_user_id INTEGER,
                actor_role TEXT NOT NULL,
                actor_name TEXT DEFAULT '',
                action TEXT NOT NULL,
                target_type TEXT NOT NULL,
                target_id TEXT NOT NULL,
                details TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS membership_subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                plan_id TEXT NOT NULL,
                amount INTEGER NOT NULL DEFAULT 0,
                payment_method TEXT NOT NULL DEFAULT 'bKash_Manual',
                sender_phone TEXT DEFAULT '',
                transaction_ref TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'PENDING_VERIFICATION',
                admin_note TEXT DEFAULT '',
                reviewed_by_admin_id INTEGER,
                reviewed_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )

        # Safe migrations for legacy data.db schemas
        ensure_columns(conn, "users", [
            ("password_hash", "TEXT NOT NULL DEFAULT ''"),
            ("password", "TEXT DEFAULT ''"),
            ("email", "TEXT DEFAULT ''"),
            ("google_sub", "TEXT DEFAULT ''"),
            ("avatar_url", "TEXT DEFAULT ''"),
            ("default_zone", "TEXT DEFAULT 'bashundhara'"),
            ("default_address", "TEXT DEFAULT ''"),
            ("default_landmark", "TEXT DEFAULT ''"),
            ("membership_expires_at", "TEXT DEFAULT ''"),
            ("is_suspended", "INTEGER NOT NULL DEFAULT 0"),
        ])
        ensure_columns(conn, "partner_shops", [
            ("username", "TEXT DEFAULT ''"),
            ("password", "TEXT DEFAULT ''"),
            ("lat", "REAL DEFAULT 23.8103"),
            ("lng", "REAL DEFAULT 90.4125"),
            ("is_online", "INTEGER NOT NULL DEFAULT 0"),
            ("services_json", "TEXT DEFAULT '[]'"),
            ("is_suspended", "INTEGER NOT NULL DEFAULT 0"),
            ("verification_status", "TEXT NOT NULL DEFAULT 'UNVERIFIED'"),
            ("verification_doc_note", "TEXT DEFAULT ''"),
        ])
        ensure_columns(conn, "bookings", [
            ("user_id", "INTEGER"),
            ("vehicle_profile_id", "INTEGER"),
            ("service_id", "TEXT DEFAULT ''"),
            ("tracking_secret", "TEXT DEFAULT ''"),
            ("otp_attempts", "INTEGER NOT NULL DEFAULT 0"),
            ("otp_verified", "INTEGER NOT NULL DEFAULT 0"),
            ("inspection_findings", "TEXT DEFAULT ''"),
            ("additional_problems", "TEXT DEFAULT ''"),
            ("landmark", "TEXT DEFAULT ''"),
            ("before_photo_path", "TEXT DEFAULT ''"),
            ("after_photo_path", "TEXT DEFAULT ''"),
            ("current_quote_version", "INTEGER NOT NULL DEFAULT 1"),
            ("service_issue_price", "INTEGER NOT NULL DEFAULT 0"),
            ("inspection_charge", "INTEGER NOT NULL DEFAULT 0"),
            ("other_charges", "INTEGER NOT NULL DEFAULT 0"),
            ("voucher_code", "TEXT DEFAULT ''"),
            ("voucher_discount", "INTEGER NOT NULL DEFAULT 0"),
            ("membership_discount", "INTEGER NOT NULL DEFAULT 0"),
            ("membership_free_visit_used", "INTEGER NOT NULL DEFAULT 0"),
            ("assigned_technician_id", "INTEGER"),
            ("invoice_number", "TEXT DEFAULT ''"),
            ("warranty_days", "INTEGER NOT NULL DEFAULT 3"),
            ("warranty_expires_at", "TEXT DEFAULT ''"),
            ("warranty_terms", "TEXT DEFAULT ''"),
            ("rating_score", "INTEGER"),
            ("rating_comment", "TEXT DEFAULT ''"),
            ("rated_at", "TEXT DEFAULT ''"),
            ("is_review_public", "INTEGER NOT NULL DEFAULT 1"),
            ("bill_condition_accepted", "INTEGER NOT NULL DEFAULT 0"),
        ])
        ensure_columns(conn, "quotation_versions", [
            ("customer_consent_accepted", "INTEGER NOT NULL DEFAULT 0"),
        ])
        ensure_columns(conn, "vouchers", [
            ("usage_limit", "INTEGER NOT NULL DEFAULT 0"),
            ("per_user_limit", "INTEGER NOT NULL DEFAULT 1"),
            ("used_count", "INTEGER NOT NULL DEFAULT 0"),
            ("min_bill", "INTEGER NOT NULL DEFAULT 0"),
            ("expires_at", "TEXT DEFAULT ''"),
        ])

        # Indexes created after column migrations
        conn.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_bookings_status ON bookings(status);
            CREATE INDEX IF NOT EXISTS idx_bookings_user ON bookings(user_id);
            CREATE INDEX IF NOT EXISTS idx_bookings_shop ON bookings(assigned_shop_id);
            CREATE INDEX IF NOT EXISTS idx_quotes_booking ON quotation_versions(booking_id);
            CREATE INDEX IF NOT EXISTS idx_hist_booking ON booking_status_history(booking_id);
            CREATE INDEX IF NOT EXISTS idx_photos_booking ON work_photos(booking_id);
            CREATE INDEX IF NOT EXISTS idx_memsub_user ON membership_subscriptions(user_id);
            """
        )

        # Migrate legacy plaintext passwords in users table to scrypt hashes safely
        for u in conn.execute("SELECT id, password, password_hash FROM users").fetchall():
            if not u["password_hash"] and u["password"]:
                conn.execute(
                    "UPDATE users SET password_hash = ?, password = '' WHERE id = ?",
                    (hash_password(u["password"]), u["id"]),
                )
            elif u["password"]:
                conn.execute("UPDATE users SET password = '' WHERE id = ?", (u["id"],))

        # Default platform settings
        if not get_setting(conn, "visit_fees", None):
            set_setting(conn, "visit_fees", DEFAULT_VISIT_FEES)
        if not get_setting(conn, "membership_plans", None):
            set_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)

        # Seed service_catalog if empty
        if conn.execute("SELECT COUNT(*) FROM service_catalog").fetchone()[0] == 0:
            conn.executemany(
                """
                INSERT INTO service_catalog
                (id, vehicle, category_label, title, title_bn, description, description_bn, price, featured, tag, accent, icon, warranty_days, photos_required, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                DEFAULT_SERVICE_CATALOG,
            )

        # Seed workshops if empty (preserved if already exists!)
        if conn.execute("SELECT COUNT(*) FROM partner_shops").fetchone()[0] == 0:
            t = now_iso()
            shops = [
                ("Bismillah Auto Care & Parts", "Md. Rafiqul Islam", "01711-000101", "bashundhara", "Bashundhara Gate / Kuril Bishwa Road, Block A Edge", 1, 0, "[]", 1, 1, 0, "VERIFIED", "Trade License & NID Checked", "DBBL Bank / bKash Merchant", 23.8223, 90.4257, t),
                ("300 Feet Bike & Quick Fix", "Sohel Rana", "01819-000102", "bashundhara", "Near Apollo / Evercare Link Road, Bashundhara R/A", 1, 1, "[]", 1, 1, 0, "VERIFIED", "Workshop Physical Audit Done", "bKash / Bank NPSB", 23.8145, 90.4310, t),
                ("Dhanmondi Metro Motors", "Kamrul Hasan", "01712-000201", "dhanmondi", "Satmasjid Road (Near Road 9/A), Dhanmondi", 1, 0, "[]", 1, 0, 0, "PENDING_REVIEW", "Pending Document Audit", "City Bank / Nagad", 23.7461, 90.3742, t),
                ("Jigatola Two-Wheeler Workshop", "Tariqul Alam", "01911-000202", "dhanmondi", "Jigatola Bus Stand / Road 5, Dhanmondi", 0, 1, "[]", 1, 0, 0, "UNVERIFIED", "", "bKash / Bank Transfer", 23.7385, 90.3735, t),
            ]
            conn.executemany(
                """
                INSERT INTO partner_shops
                (shop_name, owner_name, phone, zone, address, supports_car, supports_bike, services_json,
                 is_available, is_online, is_suspended, verification_status, verification_doc_note, payout_account, lat, lng, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                shops,
            )

        # Ensure existing legacy shops have coordinates & hashed workshop owner user accounts
        existing_shops = conn.execute("SELECT * FROM partner_shops ORDER BY id ASC").fetchall()
        for idx, sh in enumerate(existing_shops, start=1):
            if sh["lat"] is None or sh["lng"] is None:
                z_lat, z_lng = ZONE_COORDS.get(sh["zone"], (23.8103, 90.4125))
                conn.execute("UPDATE partner_shops SET lat = ?, lng = ? WHERE id = ?", (z_lat, z_lng, sh["id"]))
            # Ensure a workshop login user exists if not present
            ws_username = (sh["username"] or f"shop{idx}").lower()
            if not conn.execute("SELECT id FROM users WHERE shop_id = ? AND role = 'workshop'", (sh["id"],)).fetchone():
                if not conn.execute("SELECT id FROM users WHERE LOWER(username) = ?", (ws_username,)).fetchone():
                    conn.execute(
                        """
                        INSERT INTO users (name, phone, username, password_hash, role, shop_id, membership_plan, created_at)
                        VALUES (?, ?, ?, ?, 'workshop', ?, 'free', ?)
                        """,
                        (sh["owner_name"], sh["phone"], ws_username, hash_password(sh["password"] or "mech123"), sh["id"], now_iso()),
                    )
            if sh["password"]:
                conn.execute("UPDATE partner_shops SET password = '' WHERE id = ?", (sh["id"],))

        # Seed demo customer & demo technician if no customer/technician exists
        if not conn.execute("SELECT id FROM users WHERE role = 'customer'").fetchone():
            t = now_iso()
            exp = (datetime.now() + timedelta(days=30)).isoformat(timespec="seconds")
            conn.execute(
                """
                INSERT INTO users (name, phone, email, default_zone, default_address, default_landmark, username, password_hash, role, shop_id, membership_plan, membership_since, membership_expires_at, created_at)
                VALUES (?, ?, ?, 'bashundhara', 'House 14, Road 6, Block C, Bashundhara R/A', 'Near Evercare Gate', ?, ?, 'customer', NULL, 'silver', ?, ?, ?)
                """,
                ("Tanvir Ahmed", "01715-550112", "tanvir.ahmed@gmail.com", "customer1", hash_password("mech123"), t, exp, t),
            )
            cust_id = conn.execute("SELECT id FROM users WHERE username = 'customer1'").fetchone()["id"]
            conn.execute(
                "INSERT INTO vehicle_profiles (user_id, vehicle_type, brand_model, plate_number, year, notes, created_at) VALUES (?, 'car', 'Toyota Premio', 'DM-GA-23-4512', '2016', 'Silver Sedan', ?)",
                (cust_id, t),
            )
            conn.execute(
                "INSERT INTO vehicle_profiles (user_id, vehicle_type, brand_model, plate_number, year, notes, created_at) VALUES (?, 'bike', 'Yamaha FZ-S V3', 'DM-LA-19-8821', '2022', 'Commuter Bike', ?)",
                (cust_id, t),
            )
        else:
            c1 = conn.execute("SELECT id, email, default_address FROM users WHERE username = 'customer1'").fetchone()
            if c1 and not c1["email"]:
                conn.execute(
                    "UPDATE users SET email = 'tanvir.ahmed@gmail.com', default_zone = 'bashundhara', default_address = COALESCE(NULLIF(default_address, ''), 'House 14, Road 6, Block C, Bashundhara R/A'), default_landmark = COALESCE(NULLIF(default_landmark, ''), 'Near Evercare Gate') WHERE id = ?",
                    (c1["id"],),
                )

        if conn.execute("SELECT COUNT(*) FROM technician_profiles").fetchone()[0] == 0:
            t = now_iso()
            shop_rows = conn.execute("SELECT id, shop_name FROM partner_shops ORDER BY id ASC").fetchall()
            if shop_rows:
                s1_id = shop_rows[0]["id"]
                s2_id = shop_rows[1]["id"] if len(shop_rows) > 1 else s1_id
                tech_seeds = [
                    ("Rashed Mia", "01711-223344", "tech1", s2_id, "car,bike", "Battery Jumpstart, Bike Puncture, Clutch Cable", 4, "VERIFIED"),
                    ("Kamal Hossain", "01811-334455", "tech2", s1_id, "car", "Engine Diagnostics, Brake Service, AC Check", 6, "VERIFIED"),
                ]
                for name, phone, uname, sid, vtypes, skills, yrs, vstat in tech_seeds:
                    if not conn.execute("SELECT id FROM users WHERE LOWER(username) = ?", (uname,)).fetchone():
                        cur = conn.execute(
                            "INSERT INTO users (name, phone, username, password_hash, role, shop_id, membership_plan, created_at) VALUES (?, ?, ?, ?, 'technician', ?, 'free', ?)",
                            (name, phone, uname, hash_password("mech123"), sid, t),
                        )
                        uid = cur.lastrowid
                        conn.execute(
                            """
                            INSERT INTO technician_profiles (user_id, shop_id, name, phone, vehicle_types, skills, experience_years, verification_status, is_active, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                            """,
                            (uid, sid, name, phone, vtypes, skills, yrs, vstat, t),
                        )

        # Seed vouchers
        if conn.execute("SELECT COUNT(*) FROM vouchers").fetchone()[0] == 0:
            t = now_iso()
            exp = (datetime.now() + timedelta(days=90)).strftime("%Y-%m-%d")
            conn.executemany(
                "INSERT INTO vouchers (code, discount_type, discount_value, max_discount, usage_limit, per_user_limit, used_count, min_bill, expires_at, description, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, 1, ?)",
                [
                    ("MECH50", "flat", 50, 50, 200, 2, 200, exp, "৳50 instant off (min bill ৳200)", t),
                    ("MECH10", "percent", 10, 300, 100, 1, 300, exp, "10% off up to ৳300 (min bill ৳300)", t),
                    ("FIRST100", "flat", 100, 100, 50, 1, 400, exp, "৳100 first-time discount (min bill ৳400)", t),
                ],
            )

        # Seed ads
        if conn.execute("SELECT COUNT(*) FROM ads").fetchone()[0] == 0:
            t = now_iso()
            conn.executemany(
                "INSERT INTO ads (badge, title, subtitle, cta_text, target_filter, bg_style, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                [
                    ("BASHUNDHARA, 300FT & DHANMONDI", "Welcome to Mech — Transparent Vehicle Repair & Dispatch", "Verified workshops, customer-approved quotations before extra work, Before/After photo proof, and 4-digit OTP safety.", "Book a Service", "all", "slate", t),
                    ("BIKE CARE SPECIAL", "Flat Tire, Clutch Cable & Master Bike Tune-Up from ৳200", "Use voucher MECH50 or join Mech Silver Rider for 10% off + free visit allowance.", "Explore Bike Services", "bike", "orange", t),
                    ("CAR EMERGENCY & AC", "Car Dead Battery Jumpstart & AC Cooling Checkup", "Roadside SOS, Home Service, or zero-visit-fee In-Workshop bay.", "Explore Car Services", "car", "blue", t),
                ],
            )

        # Migrate legacy statuses & ensure quotation_versions + status_history exist for existing bookings!
        cust_row = conn.execute("SELECT id FROM users WHERE username = 'customer1'").fetchone()
        cust_id = cust_row["id"] if cust_row else None
        for b in conn.execute("SELECT * FROM bookings ORDER BY id ASC").fetchall():
            updates = {}
            if b["status"] in LEGACY_STATUS_MAP:
                updates["status"] = LEGACY_STATUS_MAP[b["status"]]
            if not b["tracking_secret"]:
                updates["tracking_secret"] = secrets.token_hex(12)
            if not b["invoice_number"]:
                updates["invoice_number"] = f"INV-{b['booking_code']}"
            if b["payment_status"] == "paid_to_platform":
                updates["payment_status"] = "VERIFIED"
            elif b["payment_status"] in ("unpaid", "on_hold", "ready_to_pay"):
                updates["payment_status"] = "UNPAID"
            if b["quote_status"] in ("none", ""):
                updates["quote_status"] = "ESTIMATE"
            elif b["quote_status"] == "pending":
                updates["quote_status"] = "PENDING_CUSTOMER"
            elif b["quote_status"] == "approved":
                updates["quote_status"] = "APPROVED"
            if not b["user_id"] and cust_id and normalize_phone(b["customer_phone"]) == normalize_phone("01715-550112"):
                updates["user_id"] = cust_id

            if updates:
                set_sql = ", ".join(f"{k} = ?" for k in updates.keys())
                conn.execute(f"UPDATE bookings SET {set_sql} WHERE id = ?", list(updates.values()) + [b["id"]])

            # Ensure initial quotation version V1 exists
            if not conn.execute("SELECT id FROM quotation_versions WHERE booking_id = ?", (b["id"],)).fetchone():
                total = int(b["visit_fee"] or 0) + int(b["parts_cost"] or 0) + int(b["labor_cost"] or 0)
                q_stat = updates.get("quote_status", b["quote_status"])
                conn.execute(
                    """
                    INSERT INTO quotation_versions
                    (booking_id, version_num, previous_total, visit_fee, parts_cost, labor_cost, inspection_charge, other_charges,
                     membership_discount, voucher_discount, new_total, reason, status, created_by_role, created_by_name, created_at)
                    VALUES (?, 1, 0, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?, 'system', 'Initial Estimate', ?)
                    """,
                    (
                        b["id"], b["visit_fee"], b["parts_cost"], b["labor_cost"],
                        b["membership_discount"] or 0, b["voucher_discount"] or 0,
                        total, b["quote_note"] or "Initial service estimate",
                        q_stat if q_stat in ("ESTIMATE", "PENDING_CUSTOMER", "APPROVED", "REJECTED") else "ESTIMATE",
                        b["created_at"],
                    ),
                )
            elif updates.get("quote_status", b["quote_status"]) in ("PENDING_CUSTOMER", "CLARIFICATION_REQUESTED", "REJECTED"):
                last_approved = conn.execute(
                    "SELECT * FROM quotation_versions WHERE booking_id = ? AND status IN ('APPROVED', 'ADMIN_CORRECTION', 'ESTIMATE') ORDER BY version_num DESC LIMIT 1",
                    (b["id"],),
                ).fetchone()
                if last_approved:
                    conn.execute(
                        """
                        UPDATE bookings
                        SET visit_fee = ?, parts_cost = ?, labor_cost = ?, inspection_charge = ?, other_charges = ?,
                            membership_discount = ?, voucher_discount = ?
                        WHERE id = ?
                        """,
                        (
                            last_approved["visit_fee"], last_approved["parts_cost"], last_approved["labor_cost"],
                            last_approved["inspection_charge"], last_approved["other_charges"],
                            last_approved["membership_discount"], last_approved["voucher_discount"], b["id"],
                        ),
                    )

            # Ensure initial status history exists
            if not conn.execute("SELECT id FROM booking_status_history WHERE booking_id = ?", (b["id"],)).fetchone():
                final_st = updates.get("status", b["status"])
                conn.execute(
                    """
                    INSERT INTO booking_status_history (booking_id, from_status, to_status, changed_by_role, changed_by_name, note, created_at)
                    VALUES (?, '', ?, 'system', 'System Migration', 'Initial status recorded', ?)
                    """,
                    (b["id"], final_st, b["created_at"]),
                )


def build_backup_zip_bytes():
    """Safely export SQLite database + uploads directory to an in-memory ZIP archive."""
    buf = io.BytesIO()
    tmp_db = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
    tmp_db.close()
    src_conn = None
    dst_conn = None
    try:
        src_conn = sqlite3.connect(DB_PATH, timeout=15)
        dst_conn = sqlite3.connect(tmp_db.name)
        src_conn.backup(dst_conn)
        dst_conn.close()
        dst_conn = None
        src_conn.close()
        src_conn = None
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(tmp_db.name, arcname="data.db")
            if os.path.isdir(UPLOADS_DIR):
                for fname in os.listdir(UPLOADS_DIR):
                    fpath = os.path.join(UPLOADS_DIR, fname)
                    if os.path.isfile(fpath):
                        zf.write(fpath, arcname=os.path.join("uploads", fname))
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()
        if os.path.exists(tmp_db.name):
            os.remove(tmp_db.name)
    return buf.getvalue()
