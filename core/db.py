import contextlib
import hashlib
import hmac
import io
import json
import math
import os
import queue
import re
import secrets
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime, timedelta, timezone
try:
    from zoneinfo import ZoneInfo
    _DHAKA_TZ = ZoneInfo("Asia/Dhaka")
except Exception:  # shortcut: fixed UTC+6 fallback if host lacks tzdata; BD has no DST
    _DHAKA_TZ = None

try:
    import psycopg
    from psycopg.rows import dict_row as _pg_dict_row
except ImportError:
    psycopg = None
    _pg_dict_row = None

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_local_env_files():
    """Load .env.local and .env into os.environ without overriding explicit environment variables."""
    if os.environ.get("MECH_SKIP_DOTENV") == "1":
        return
    for fname in (".env.local", ".env"):
        fpath = os.path.join(BASE_DIR, fname)
        if not os.path.isfile(fpath):
            continue
        try:
            with open(fpath, "r", encoding="utf-8") as fh:
                for raw_line in fh:
                    line = raw_line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k = k.strip()
                    v = v.strip().strip('"').strip("'")
                    if k and k not in os.environ:
                        os.environ[k] = v
        except OSError:
            pass


_load_local_env_files()

DATA_DIR = os.environ.get("DATA_DIR", BASE_DIR)
UPLOADS_DIR = os.path.join(DATA_DIR, "uploads")
DB_PATH = os.path.join(DATA_DIR, "data.db")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
USE_POSTGRES = bool(
    DATABASE_URL
    and (DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://"))
    and psycopg is not None
)


def is_production_env(env=None):
    src = env if env is not None else os.environ
    return bool(
        str(src.get("RENDER", "")).strip()
        or str(src.get("RENDER_EXTERNAL_URL", "")).strip()
        or str(src.get("DJANGO_ENV", "")).strip().lower() == "production"
        or str(src.get("MECH_REQUIRE_POSTGRES", "")).strip() == "1"
    )


def enforce_production_database_config(env=None):
    src = env if env is not None else os.environ
    db_url = str(src.get("DATABASE_URL", "")).strip()
    has_pg = bool(db_url and (db_url.startswith("postgres://") or db_url.startswith("postgresql://")) and psycopg is not None)
    if is_production_env(src) and not has_pg:
        raise RuntimeError(
            "Production environment requires a valid PostgreSQL DATABASE_URL (refusing to fall back to SQLite)."
        )


enforce_production_database_config()
DB_ENGINE = "postgresql" if USE_POSTGRES else "sqlite"
DBIntegrityError = (
    (sqlite3.IntegrityError, psycopg.IntegrityError)
    if psycopg is not None
    else (sqlite3.IntegrityError,)
)
DEFAULT_WHATSAPP_PHONE = os.environ.get("WHATSAPP_BUSINESS_PHONE", "01700000000").strip() or "01700000000"

ZONE_COORDS = {
    "bashundhara": (23.8191, 90.4368),
    "mirpur": (23.8069, 90.3687),
    "uttara": (23.8759, 90.3795),
    "banani": (23.7937, 90.4066),
    "gulshan": (23.7925, 90.4078),
    "mohammadpur": (23.7662, 90.3589),
    "motijheel": (23.7330, 90.4172),
    "dhanmondi": (23.7461, 90.3742),
    "300ft": (23.8286, 90.4570),
    "100ft": (23.7984, 90.4426),
}

ZONE_LABELS = {
    "bashundhara": "Bashundhara R/A",
    "mirpur": "Mirpur",
    "uttara": "Uttara",
    "banani": "Banani",
    "gulshan": "Gulshan",
    "mohammadpur": "Mohammadpur",
    "motijheel": "Motijheel",
    "dhanmondi": "Dhanmondi",
    "300ft": "300 Feet Corridor",
    "100ft": "100 Feet Corridor",
}

DEFAULT_VISIT_FEES = {
    "home": {"car": 400, "bike": 250},
    "roadside": {"car": 600, "bike": 350},
    "in_workshop": {"car": 0, "bike": 0},
}

DEFAULT_COMMISSION_CONFIG = {
    "default_rate_pct": 0.0,
    "calculation_base": "labor_and_parts",
    "settlement_cycle": "weekly",
    "configured": False,
}

VALID_COMMISSION_BASES = {"labor_only", "parts_only", "labor_and_parts", "gross_total"}

DEFAULT_DIAGNOSIS_CONFIG = {
    "car": {
        "roadside": {"visit_fee": 600, "diagnosis_fee": 300, "included_minutes": 30, "inspection_scope": "Battery/alternator load check, fluid/coolant leak check, starter/ignition & OBD fault scan"},
        "home": {"visit_fee": 400, "diagnosis_fee": 300, "included_minutes": 40, "inspection_scope": "Complete multi-point mechanical, electrical & OBD preliminary inspection at parking"},
        "in_workshop": {"visit_fee": 0, "diagnosis_fee": 250, "included_minutes": 45, "inspection_scope": "Bay lift underbody inspection, brake/suspension check & computer diagnostics"},
    },
    "bike": {
        "roadside": {"visit_fee": 350, "diagnosis_fee": 150, "included_minutes": 25, "inspection_scope": "Spark/ignition coil test, battery/rectifier check, fuel delivery & compression check"},
        "home": {"visit_fee": 250, "diagnosis_fee": 150, "included_minutes": 30, "inspection_scope": "Electrical, carburetor/FI, clutch/chain & brake preliminary inspection"},
        "in_workshop": {"visit_fee": 0, "diagnosis_fee": 100, "included_minutes": 35, "inspection_scope": "Full workshop bench inspection & electrical diagnostics"},
    },
    "zone_adjustments": {
        "bashundhara": 0,
        "300ft": 0,
        "100ft": 0,
        "dhanmondi": 0,
    },
}

ALL_WORKSHOP_CAPABILITIES = [
    "general_repair",
    "battery_electrical",
    "tire_puncture",
    "brake_clutch",
    "ac_cooling",
    "obd_diagnostics",
    "engine_overhaul",
    "towing_recovery",
]

DIAGNOSIS_SYMPTOM_OPTIONS = [
    {"id": "wont_start", "label": "Vehicle will not start", "label_bn": "গাড়ি স্টার্ট নিচ্ছে না"},
    {"id": "unusual_sound", "label": "Unusual sound", "label_bn": "অস্বাভাবিক শব্দ হচ্ছে"},
    {"id": "vibration", "label": "Vibration or shaking", "label_bn": "অতিরিক্ত কাঁপুনি হচ্ছে"},
    {"id": "smoke", "label": "Exhaust or engine smoke", "label_bn": "ধোঁয়া বের হচ্ছে"},
    {"id": "fluid_leak", "label": "Fluid or oil leakage", "label_bn": "তেল বা ফ্লুইড লিক করছে"},
    {"id": "overheating", "label": "Engine overheating", "label_bn": "ইঞ্জিন অতিরিক্ত গরম হচ্ছে"},
    {"id": "power_loss", "label": "Loss of power / poor pickup", "label_bn": "পিকআপ বা শক্তি কমে গেছে"},
    {"id": "dashboard_warning", "label": "Dashboard warning light", "label_bn": "ড্যাশবোর্ডে ওয়ার্নিং লাইট জ্বলছে"},
    {"id": "other_symptom", "label": "Other symptoms", "label_bn": "অন্যান্য লক্ষণ"},
]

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
            "4-digit OTP completion verification",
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
            "10% off repair labour charges",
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
            "20% off repair labour charges",
            "3 free Home/SOS visit fees per month",
            "14-day extended workmanship warranty",
        ],
    },
    "platinum": {
        "id": "platinum",
        "name": "MECH Platinum Shield",
        "price": 1199,
        "period": "month",
        "discount_pct": 25,
        "free_visits": 5,
        "warranty_days": 21,
        "perks": [
            "25% off repair labour charges",
            "5 free Home/SOS visit fees per month",
            "21-day extended workmanship warranty",
            "Priority SOS dispatch response",
        ],
    },
}

DEFAULT_SERVICE_CATALOG = [
    ("bike-puncture", "bike", "Motorcycle Service", "Flat Tire / Puncture Repair", "বাইক চাকা পাংচার ও টিউব/টিউবলেস রিপেয়ার", "Tubeless mushroom plug or tube patch, valve check, and portable air pressure refill.", "টিউবলেস প্লাগ বা টিউব প্যাচ, ভালভ চেক এবং সঠিক এয়ার প্রেসার রিফিল।", 250, 1, "Common", "#CC5828", "tire", 3, 1, "tire_puncture", 10),
    ("bike-battery", "bike", "Motorcycle Service", "Dead Battery / Self-Start Fix", "বাইক ব্যাটারি ডাউন ও সেলফ-স্টার্ট সমস্যা", "Jumpstart, terminal cleaning, voltage & charging coil check for bikes & scooters.", "জাম্পস্টার্ট, টার্মিনাল পরিষ্কার ও ব্যাটারি চার্জিং ভোল্টেজ পরীক্ষা।", 300, 1, "Common", "#536B82", "battery", 3, 1, "battery_electrical", 20),
    ("bike-chain", "bike", "Motorcycle Service", "Chain Sprocket Tune & Lube", "চেইন স্প্রকেট অ্যাডজাস্টমেন্ট ও লুব্রিকেশন", "Chain slack tensioning, sprocket wear check, cleaning, and heavy-duty chain lube.", "চেইন টাইট করা, স্প্রকেট যাচাই, ক্লিনিং এবং হেভি-ডিউটি চেইন লুব।", 200, 0, "Maintenance", "#232B32", "chain", 3, 0, "general_repair", 30),
    ("bike-clutch", "bike", "Motorcycle Service", "Clutch Cable & Free-Play Fix", "বাইক ক্লাচ ক্যাবল পরিবর্তন ও ফ্রি-প্লে সেটিং", "Snapped or sticky clutch cable replacement, lever lubrication, and gear shift check.", "ছেঁড়া বা শক্ত ক্লাচ ক্যাবল পরিবর্তন, লিভার লুব ও গিয়ার শিফট সেটিং।", 350, 1, "Popular", "#536B82", "clutch", 7, 1, "brake_clutch", 40),
    ("bike-brake", "bike", "Motorcycle Service", "Brake Pad & Disc Servicing", "ব্রেক প্যাড, সু ও ডিস্ক ব্রেক সার্ভিসিং", "Front/rear brake pad inspection, caliper cleaning, drum adjustment, and fluid top-up.", "ডিস্ক বা ড্রাম ব্রেক ক্লিনিং, অ্যাডজাস্টমেন্ট এবং ব্রেক অয়েল পরীক্ষা।", 400, 0, "Safety", "#CC5828", "brake", 7, 1, "brake_clutch", 50),
    ("bike-oil", "bike", "Motorcycle Service", "Engine Oil & Filter Change", "ইঞ্জিন অয়েল ও অয়েল ফিল্টার পরিবর্তন", "Full oil drain, strainer/filter cleaning, and fresh synthetic or mineral oil service.", "পুরনো অয়েল ড্রেন, ফিল্টার পরিষ্কার ও নতুন ইঞ্জিন অয়েল রিফিল (পার্টস আলাদা)।", 450, 0, "Maintenance", "#232B32", "oil", 3, 0, "general_repair", 60),
    ("bike-spark", "bike", "Motorcycle Service", "Engine Starting / Electrical Fault", "ইঞ্জিন স্টার্ট নিচ্ছে না / ইলেকট্রিক্যাল সমস্যা", "Ignition coil test, spark plug cleaning/replacement, wiring & fuel line check.", "ইগনিশন ও স্পার্ক প্লাগ চেক, প্লাগ পরিষ্কার বা পরিবর্তন এবং ফুয়েল লাইন পরীক্ষা।", 320, 0, "Diagnostics", "#536B82", "engine", 5, 1, "battery_electrical", 70),
    ("bike-master", "bike", "Motorcycle Service", "Full Motorcycle Master Tune-Up", "বাইক কমপ্লিট মাস্টার সার্ভিসিং", "Complete 18-point workshop checkup: carburetor/FI cleaning, air filter, brakes, chain & wiring.", "কার্বুরেটর/এফআই ক্লিনিং, এয়ার ফিল্টার, ব্রেক, চেইন ও ইলেকট্রিক্যাল চেকআপ।", 950, 0, "Workshop", "#232B32", "wrench", 7, 1, "general_repair", 80),
    ("car-battery", "car", "Car Service", "Car Dead Battery / Jumpstart", "কার ব্যাটারি ডাউন ও জাম্পস্টার্ট", "Heavy-duty jumpstart cables, alternator output test, and terminal corrosion cleanup.", "হাই-অ্যাম্প জাম্পস্টার্ট, অল্টারনেটর চার্জিং টেস্ট ও টার্মিনাল ক্লিনিং।", 500, 1, "Common", "#536B82", "battery", 3, 1, "battery_electrical", 110),
    ("car-tire", "car", "Car Service", "Flat Tire / Stepney Swap & Patch", "গাড়ির চাকা পরিবর্তন ও পাংচার রিপেয়ার", "Hydraulic jack stepney replacement or on-spot tubeless repair & PSI check.", "হাইড্রোলিক জ্যাক দিয়ে স্টেপনি লাগানো অথবা স্পটেই পাংচার সারানো।", 450, 1, "Common", "#CC5828", "tire", 3, 1, "tire_puncture", 120),
    ("car-clutch", "car", "Car Service", "Clutch / Gear Shifting Problem", "কার ক্লাচ ক্যাবল, ফ্রি-প্লে ও গিয়ার সমস্যা", "Clutch pedal free-play calibration, master/slave cylinder check, and pressure plate diagnosis.", "ক্লাচ প্যাডেল ফ্রি-প্লে সেটিং, মাস্টার সিলিন্ডার ও প্রেসার প্লেট চেক।", 850, 1, "Mechanical", "#536B82", "clutch", 7, 1, "brake_clutch", 130),
    ("car-overheat", "car", "Car Service", "Engine Overheating & Coolant Fix", "ইঞ্জিন ওভারহিটিং ও রেডিয়েটর কুল্যান্ট চেক", "Radiator hose leak check, thermostat & cooling fan inspection, and coolant bleeding.", "রেডিয়েটর লিক, ফ্যান ও থার্মোস্ট্যাট পরীক্ষা এবং কুল্যান্ট রিফিল।", 900, 0, "Urgent", "#CC5828", "coolant", 7, 1, "engine_overhaul", 140),
    ("car-brake", "car", "Car Service", "Brake Pad, Rotor & ABS Check", "কার ব্রেক প্যাড, ডিস্ক ও ব্রেক ফ্লুইড সার্ভিস", "Front/rear brake pad servicing, caliper pin greasing, and brake fluid bleeding.", "চার চাকার ব্রেক প্যাড চেক, ক্যালিপার গ্রীজিং ও ব্রেক অয়েল ব্লিডিং।", 1100, 0, "Safety", "#CC5828", "brake", 7, 1, "brake_clutch", 150),
    ("car-ac", "car", "Car Service", "Car AC Cooling & Gas Check", "কার এসি কুলিং চেক ও গ্যাস রিফিল", "AC compressor pressure test, cabin filter cleaning, condenser wash & R134a check.", "এসি কম্প্রেসর প্রেসার চেক, কেবিন ফিল্টার ক্লিনিং ও গ্যাস পরীক্ষা।", 1200, 1, "Comfort", "#536B82", "ac", 7, 1, "ac_cooling", 160),
    ("car-engine", "car", "Car Service", "Starting / Electrical & OBD Scan", "গাড়ি স্টার্ট সমস্যা ও কম্পিউটার OBD স্ক্যান", "Starter motor, fuel pump relay, ignition coil & OBD-II fault code scanning.", "স্টার্টার মোটর, ফুয়েল পাম্প, ইগনিশন ও কম্পিউটার OBD স্ক্যানিং।", 750, 0, "Diagnostics", "#536B82", "engine", 7, 1, "obd_diagnostics", 170),
    ("car-suspension", "car", "Car Service", "Steering & Suspension Noise Check", "স্টিয়ারিং ও সাসপেনশন শব্দ/চেকআপ", "Tie-rod, ball joint, shock absorber, bush & steering rack inspection.", "টাই-রড, বল জয়েন্ট, শক অ্যাবজরবার ও স্টিয়ারিং র‍্যাক পরীক্ষা।", 950, 0, "Chassis", "#232B32", "wrench", 7, 1, "general_repair", 180),
    ("car-tuneup", "car", "Car Service", "Periodic Car Tune-Up & Oil Service", "সম্পূর্ণ কার টিউন-আপ ও অয়েল সার্ভিস", "Engine oil + filter change, spark plug & throttle body clean, fluid top-up.", "ইঞ্জিন অয়েল ও ফিল্টার পরিবর্তন, থ্রটল বডি ক্লিনিং ও ফ্লুইড চেক।", 1500, 0, "Workshop", "#232B32", "oil", 7, 1, "general_repair", 190),
]

LEGACY_STATUS_MAP = {
    "pending": "REQUESTED",
    "confirmed": "ACCEPTED",
    "dispatched": "IN_PROGRESS",
    "quote_pending": "AWAITING_CUSTOMER_APPROVAL",
    "quote_approved": "IN_PROGRESS",
    "in_shop": "IN_PROGRESS",
    "completed": "COMPLETED",
    "cancelled": "CANCELLED",
    "TECHNICIAN_ASSIGNED": "ACCEPTED",
    "EN_ROUTE": "IN_PROGRESS",
    "ARRIVED": "IN_PROGRESS",
    "INSPECTION_IN_PROGRESS": "IN_PROGRESS",
    "QUOTE_PENDING_CUSTOMER": "AWAITING_CUSTOMER_APPROVAL",
    "QUOTE_APPROVED": "IN_PROGRESS",
    "REPAIR_IN_PROGRESS": "IN_PROGRESS",
    "COMPLETION_SUBMITTED": "REPAIR_COMPLETED",
    "CUSTOMER_CONFIRMATION_PENDING": "REPAIR_COMPLETED",
}

LEGACY_PAYMENT_MAP = {
    "UNPAID": "PAYMENT_PENDING",
    "unpaid": "PAYMENT_PENDING",
    "on_hold": "PAYMENT_PENDING",
    "ready_to_pay": "PAYMENT_PENDING",
    "PENDING_VERIFICATION": "PAYMENT_VERIFICATION_PENDING",
    "VERIFIED": "PAID",
    "paid_to_platform": "PAID",
}


def dhaka_now():
    tz = _DHAKA_TZ or timezone(timedelta(hours=6))
    return datetime.now(tz).replace(tzinfo=None)


def now_iso():
    return dhaka_now().isoformat(timespec="seconds")


def hash_password(password):
    from django.conf import settings as dj_settings
    if dj_settings.configured:
        from django.contrib.auth.hashers import make_password
        return make_password(password)
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt}${dk.hex()}"


def verify_password(password, stored_hash):
    """Verify passwords via Django's configured hashers (PBKDF2 + legacy scrypt$)."""
    if not password or not stored_hash:
        return False
    from django.conf import settings as dj_settings
    if dj_settings.configured:
        from django.contrib.auth.hashers import check_password
        return bool(check_password(password, stored_hash))
    if not str(stored_hash).startswith("scrypt$"):
        return False
    parts = str(stored_hash).split("$")
    if len(parts) != 3:
        return False
    _, salt, expected_hex = parts
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1, dklen=32)
    return hmac.compare_digest(dk.hex(), expected_hex)


def validate_password_policy(raw_password, label="Password"):
    """Enforce identical password rules across register, login, and password reset via Django validators."""
    pw = str(raw_password or "").strip()
    from django.conf import settings as dj_settings
    if dj_settings.configured:
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError
        if len(pw) < 8 or len(pw) > 128:
            return "", f"{label} must be between 8 and 128 characters."
        try:
            validate_password(pw)
        except ValidationError as exc:
            msg = "; ".join(exc.messages) if exc.messages else f"{label} does not meet password requirements."
            return "", msg
        return pw, ""
    if len(pw) < 8 or len(pw) > 128:
        return "", f"{label} must be between 8 and 128 characters."
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in pw):
        return "", f"{label} contains invalid control characters."
    return pw, ""


def sanitize_text(val, max_len=300):
    """Strip unsafe ASCII control characters and enforce max length on user input."""
    if val is None:
        return ""
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(val))
    return s.strip()[:max_len]


# ── Strict Bangladesh Phone & Financial Validators ───────────────────────────

BD_PHONE_ERROR = "Please enter a valid Bangladesh mobile number (013–019, 11 digits). / অনুগ্রহ করে সঠিক বাংলাদেশি মোবাইল নম্বর লিখুন (01XXXXXXXXX)।"


def validate_bd_phone(raw_phone):
    """
    Validate and normalize Bangladesh mobile numbers:
    Accepts 01XXXXXXXXX, +8801XXXXXXXXX, or 8801XXXXXXXXX (with spaces/hyphens).
    Returns (normalized_11_digit_str, error_message).
    """
    if raw_phone is None or isinstance(raw_phone, bool):
        return "", BD_PHONE_ERROR
    s = str(raw_phone).strip()
    if not s:
        return "", BD_PHONE_ERROR
    # Reject strings containing letters or unexpected symbols
    if not re.match(r"^[+\d\s\-()]+$", s):
        return "", BD_PHONE_ERROR
    # Convert Bangla digits ০-৯ if typed in Bengali keyboard
    bn_digits = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
    cleaned = re.sub(r"[\s\-()]", "", s.translate(bn_digits))
    if cleaned.startswith("+880"):
        cleaned = "0" + cleaned[4:]
    elif cleaned.startswith("880") and len(cleaned) == 13:
        cleaned = "0" + cleaned[3:]
    elif cleaned.startswith("+"):
        return "", BD_PHONE_ERROR

    if not re.match(r"^01[3-9]\d{8}$", cleaned):
        return "", BD_PHONE_ERROR
    return cleaned, ""


def normalize_phone(phone):
    """Normalize phone for lookups; returns 11-digit BD number if valid, else digits fallback."""
    valid, err = validate_bd_phone(phone)
    if not err and valid:
        return valid
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) == 13 and digits.startswith("8801"):
        return digits[2:]
    return digits[-11:] if len(digits) >= 11 else digits


def parse_bdt_amount(val, field_label="Amount", max_val=5_000_000, allow_zero=True):
    """Strictly validate integer BDT financial fields; rejects negatives, NaN, Infinity, booleans, or garbage."""
    if isinstance(val, bool) or val is None or val == "":
        raise ValueError(f"{field_label} must be a valid non-negative number.")
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val) or not val.is_integer():
            raise ValueError(f"{field_label} must be a whole BDT integer.")
        num = int(val)
    elif isinstance(val, int):
        num = val
    elif isinstance(val, str):
        s = val.strip()
        if not re.match(r"^\d+$", s):
            raise ValueError(f"{field_label} must be a valid non-negative BDT integer.")
        num = int(s)
    else:
        raise ValueError(f"Invalid {field_label}.")

    if num < 0 or (not allow_zero and num == 0):
        raise ValueError(f"{field_label} must be {'at least 1' if not allow_zero else '0 or greater'}.")
    if num > max_val:
        raise ValueError(f"{field_label} exceeds the maximum allowed limit (৳{max_val:,}).")
    return num


def parse_positive_qty(val, field_label="Quantity", max_qty=500):
    return parse_bdt_amount(val, field_label=field_label, max_val=max_qty, allow_zero=False)


def validate_otp_digits(val):
    if val is None or isinstance(val, bool):
        return ""
    bn_digits = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
    s = re.sub(r"\s+", "", str(val).strip().translate(bn_digits))
    return s if re.match(r"^\d{4}$", s) else ""


_PG_NO_ID_TABLES = {
    "platform_settings",
    "sessions",
    "login_attempts",
    "service_catalog",
    "media_files",
    "blocked_phones",
}


class _PgRow(dict):
    """Dict-like row that also supports integer indexing (row[0]) like sqlite3.Row."""

    def __init__(self, mapping):
        super().__init__(mapping)
        self._values = list(mapping.values())

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


def _translate_sql_to_pg(sql):
    """Translate SQLite-flavored SQL (?, AUTOINCREMENT, REAL) to PostgreSQL syntax."""
    s = sql.strip()
    if not s:
        return ""
    if s.upper().startswith("PRAGMA "):
        return ""
    # Replace ? placeholders outside single-quoted string literals with %s
    out = []
    in_quote = False
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "'":
            out.append(ch)
            if in_quote and i + 1 < n and s[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_quote = not in_quote
        elif ch == "?" and not in_quote:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    pg_sql = "".join(out)
    pg_sql = re.sub(r"\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b", "SERIAL PRIMARY KEY", pg_sql, flags=re.IGNORECASE)
    pg_sql = re.sub(r"\bREAL\b", "DOUBLE PRECISION", pg_sql)
    return pg_sql


def _split_sql_script(script):
    """Split multi-statement SQL script on semicolons outside single-quoted strings."""
    stmts = []
    buf = []
    in_quote = False
    i = 0
    n = len(script)
    while i < n:
        ch = script[i]
        if ch == "'":
            buf.append(ch)
            if in_quote and i + 1 < n and script[i + 1] == "'":
                buf.append("'")
                i += 2
                continue
            in_quote = not in_quote
        elif ch == ";" and not in_quote:
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


class _PgCursorWrapper:
    def __init__(self, raw_cur, lastrowid=None):
        self._cur = raw_cur
        self.lastrowid = lastrowid

    @property
    def rowcount(self):
        return self._cur.rowcount if self._cur is not None else 0

    def fetchone(self):
        if self._cur is None or self._cur.description is None:
            return None
        row = self._cur.fetchone()
        return _PgRow(row) if row is not None else None

    def fetchall(self):
        if self._cur is None or self._cur.description is None:
            return []
        return [_PgRow(r) for r in self._cur.fetchall()]


class _PgConnWrapper:
    """Thin compatibility wrapper so existing sqlite3-style queries run transparently on PostgreSQL."""

    def __init__(self, raw_conn):
        self._conn = raw_conn

    def execute(self, sql, params=()):
        pg_sql = _translate_sql_to_pg(sql)
        if not pg_sql:
            return _PgCursorWrapper(None)
        cur = self._conn.cursor(row_factory=_pg_dict_row)
        insert_m = re.match(r"^\s*INSERT\s+INTO\s+([A-Za-z_][A-Za-z0-9_]*)\b", pg_sql, flags=re.IGNORECASE)
        want_id = bool(
            insert_m
            and insert_m.group(1).lower() not in _PG_NO_ID_TABLES
            and "RETURNING" not in pg_sql.upper()
            and "ON CONFLICT" not in pg_sql.upper()
        )
        if want_id:
            pg_sql = pg_sql.rstrip(";") + " RETURNING id"
        cur.execute(pg_sql, tuple(params) if params else ())
        last_id = None
        if want_id:
            row = cur.fetchone()
            if row and "id" in row:
                last_id = row["id"]
        return _PgCursorWrapper(cur, lastrowid=last_id)

    def executemany(self, sql, seq_of_params):
        pg_sql = _translate_sql_to_pg(sql)
        if not pg_sql:
            return _PgCursorWrapper(None)
        cur = self._conn.cursor(row_factory=_pg_dict_row)
        cur.executemany(pg_sql, [tuple(p) for p in seq_of_params])
        return _PgCursorWrapper(cur)

    def executescript(self, script):
        for stmt in _split_sql_script(script):
            self.execute(stmt)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


_PG_POOL = queue.LifoQueue(maxsize=8)
_PG_POOL_MAX_IDLE_SEC = 180.0


def _open_pg_raw_conn():
    pg_url = DATABASE_URL
    if pg_url.startswith("postgres://"):
        pg_url = "postgresql://" + pg_url[len("postgres://"):]
    return psycopg.connect(pg_url, connect_timeout=15)


def _acquire_pg_raw_conn():
    now = time.monotonic()
    while True:
        try:
            raw, returned_at = _PG_POOL.get_nowait()
        except queue.Empty:
            return _open_pg_raw_conn()
        if raw.closed or (now - returned_at) > _PG_POOL_MAX_IDLE_SEC:
            try:
                raw.close()
            except Exception:
                pass
            continue
        return raw


def _release_pg_raw_conn(raw, broken=False):
    if broken or raw is None or raw.closed:
        try:
            if raw is not None:
                raw.close()
        except Exception:
            pass
        return
    try:
        _PG_POOL.put_nowait((raw, time.monotonic()))
    except queue.Full:
        try:
            raw.close()
        except Exception:
            pass


@contextlib.contextmanager
def get_conn(readonly=False):
    if USE_POSTGRES:
        raw = _acquire_pg_raw_conn()
        if readonly:
            try:
                raw.autocommit = True
            except Exception:
                pass
        conn = _PgConnWrapper(raw)
        broken = False
        try:
            yield conn
            if not readonly:
                conn.commit()
        except Exception as exc:
            broken = isinstance(exc, (psycopg.OperationalError, psycopg.InterfaceError)) or raw.closed
            if not broken and not readonly:
                try:
                    conn.rollback()
                except Exception:
                    broken = True
            raise
        finally:
            if readonly and not broken and not raw.closed:
                try:
                    raw.autocommit = False
                except Exception:
                    broken = True
            _release_pg_raw_conn(raw, broken=broken)
        return

    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.execute("PRAGMA cache_size = -16000")
    conn.execute("PRAGMA mmap_size = 67108864")
    conn.execute("PRAGMA busy_timeout = 10000")
    try:
        yield conn
        if not readonly:
            conn.commit()
    except Exception:
        if not readonly:
            conn.rollback()
        raise
    finally:
        conn.close()


def ensure_columns(conn, table_name, columns):
    if USE_POSTGRES:
        existing = {
            row["column_name"]
            for row in conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = ?",
                (table_name,),
            ).fetchall()
        }
    else:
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


def get_all_settings(conn, defaults_map=None):
    """Fetch all rows from platform_settings in 1 query and merge with defaults."""
    out = dict(defaults_map or {})
    for row in conn.execute("SELECT key, value_json FROM platform_settings").fetchall():
        k = row["key"]
        try:
            out[k] = json.loads(row["value_json"])
        except Exception:
            pass
    return out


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


def create_notification(conn, user_id=None, role="customer", shop_id=None, booking_code="", category="booking", title="", message=""):
    """Insert an in-app notification for a customer, workshop, or admin."""
    if not title and not message:
        return
    conn.execute(
        """
        INSERT INTO notifications (user_id, role, shop_id, booking_code, category, title, message, is_read, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (
            user_id,
            str(role or "customer")[:24],
            shop_id,
            str(booking_code or "")[:32],
            str(category or "booking")[:32],
            str(title or "")[:160],
            str(message or "")[:500],
            now_iso(),
        ),
    )


def init_db():
    os.makedirs(UPLOADS_DIR, exist_ok=True)
    with get_conn() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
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
                odometer_km INTEGER DEFAULT 0,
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
                supports_sos INTEGER NOT NULL DEFAULT 1,
                supports_home INTEGER NOT NULL DEFAULT 1,
                supports_in_workshop INTEGER NOT NULL DEFAULT 1,
                capabilities_json TEXT DEFAULT '["general_repair","battery_electrical","tire_puncture","brake_clutch","ac_cooling","obd_diagnostics"]',
                is_available INTEGER NOT NULL DEFAULT 1,
                is_online INTEGER NOT NULL DEFAULT 0,
                is_suspended INTEGER NOT NULL DEFAULT 0,
                verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED',
                verification_doc_note TEXT DEFAULT '',
                payout_account TEXT DEFAULT 'bKash / Bank',
                lat REAL DEFAULT 23.8191,
                lng REAL DEFAULT 90.4368,
                username TEXT DEFAULT '',
                password TEXT DEFAULT '',
                services_json TEXT DEFAULT '[]',
                created_at TEXT NOT NULL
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
                accent TEXT DEFAULT '#CC5828',
                icon TEXT DEFAULT 'wrench',
                image_path TEXT DEFAULT '',
                required_capability TEXT DEFAULT 'general_repair',
                display_order INTEGER NOT NULL DEFAULT 100,
                warranty_days INTEGER NOT NULL DEFAULT 3,
                photos_required INTEGER NOT NULL DEFAULT 1,
                is_active INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                vehicle_profile_id INTEGER,
                service_id TEXT DEFAULT '',
                booking_type TEXT NOT NULL DEFAULT 'specific_issues',
                booking_code TEXT NOT NULL UNIQUE,
                client_request_id TEXT DEFAULT '',
                tracking_secret TEXT NOT NULL DEFAULT '',
                completion_code TEXT NOT NULL DEFAULT '',
                otp_attempts INTEGER NOT NULL DEFAULT 0,
                otp_verified INTEGER NOT NULL DEFAULT 0,
                otp_used INTEGER NOT NULL DEFAULT 0,
                customer_name TEXT NOT NULL,
                customer_phone TEXT NOT NULL,
                zone TEXT NOT NULL,
                service_mode TEXT NOT NULL,
                vehicle_type TEXT NOT NULL,
                vehicle_model TEXT DEFAULT '',
                vehicle_plate TEXT DEFAULT '',
                odometer_km INTEGER,
                issue_category TEXT NOT NULL,
                issue_notes TEXT DEFAULT '',
                reported_symptoms_json TEXT DEFAULT '[]',
                inspection_findings TEXT DEFAULT '',
                additional_problems TEXT DEFAULT '',
                completion_notes TEXT DEFAULT '',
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
                diagnosis_fee INTEGER NOT NULL DEFAULT 0,
                additional_visit_fee INTEGER NOT NULL DEFAULT 0,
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
                repair_status TEXT NOT NULL DEFAULT 'NOT_STARTED',
                bill_condition_accepted INTEGER NOT NULL DEFAULT 0,
                escalated_to_shop INTEGER NOT NULL DEFAULT 0,
                payment_method TEXT NOT NULL DEFAULT 'bKash_Manual',
                payment_status TEXT NOT NULL DEFAULT 'PAYMENT_PENDING',
                workshop_cash_received INTEGER NOT NULL DEFAULT 0,
                shop_payout_status TEXT NOT NULL DEFAULT 'PENDING',
                assigned_shop_id INTEGER,
                assigned_technician_id INTEGER,
                assigned_mechanic_name TEXT DEFAULT '',
                accepted_at TEXT DEFAULT '',
                completed_repair_at TEXT DEFAULT '',
                invoice_number TEXT DEFAULT '',
                warranty_days INTEGER NOT NULL DEFAULT 3,
                warranty_expires_at TEXT DEFAULT '',
                warranty_terms TEXT DEFAULT '',
                rating_score INTEGER,
                rating_comment TEXT DEFAULT '',
                rated_at TEXT DEFAULT '',
                is_review_public INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'SEARCHING_WORKSHOP',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (assigned_shop_id) REFERENCES partner_shops(id)
            );

            CREATE TABLE IF NOT EXISTS booking_issues (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL,
                problem_id TEXT NOT NULL,
                problem_name_snapshot TEXT NOT NULL,
                problem_name_bn_snapshot TEXT DEFAULT '',
                customer_description TEXT DEFAULT '',
                estimated_price_snapshot INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS diagnosis_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL,
                shop_id INTEGER NOT NULL,
                outcome_type TEXT NOT NULL,
                findings TEXT NOT NULL,
                checks_performed TEXT NOT NULL,
                recommended_work TEXT NOT NULL,
                required_parts TEXT DEFAULT '',
                estimated_repair_cost INTEGER NOT NULL DEFAULT 0,
                required_equipment TEXT DEFAULT '',
                next_diagnostic_step TEXT DEFAULT '',
                photo_paths_json TEXT DEFAULT '[]',
                created_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS additional_visit_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL,
                shop_id INTEGER NOT NULL,
                quotation_version_id INTEGER,
                reason_category TEXT NOT NULL,
                fault_party TEXT NOT NULL DEFAULT 'GENUINE_PARTS_OR_EQUIPMENT',
                required_parts_json TEXT DEFAULT '[]',
                parts_total INTEGER NOT NULL DEFAULT 0,
                additional_labor INTEGER NOT NULL DEFAULT 0,
                additional_transport_fee INTEGER NOT NULL DEFAULT 0,
                towing_transfer_fee INTEGER NOT NULL DEFAULT 0,
                expected_return_slot TEXT NOT NULL,
                explanation TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING_CUSTOMER',
                customer_choice TEXT DEFAULT '',
                customer_note TEXT DEFAULT '',
                responded_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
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
                diagnosis_fee INTEGER NOT NULL DEFAULT 0,
                additional_visit_fee INTEGER NOT NULL DEFAULT 0,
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
                quantity INTEGER NOT NULL DEFAULT 1,
                unit_price INTEGER NOT NULL DEFAULT 0,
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
                status TEXT NOT NULL DEFAULT 'PAYMENT_VERIFICATION_PENDING',
                submitted_by_user_id INTEGER,
                verified_by_admin_id INTEGER,
                verification_note TEXT DEFAULT '',
                verified_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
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
                processed_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS workshop_settlements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL UNIQUE,
                shop_id INTEGER NOT NULL,
                gross_amount INTEGER NOT NULL,
                platform_commission INTEGER NOT NULL,
                net_shop_payout INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                payout_reference TEXT DEFAULT '',
                settled_by_admin_id INTEGER,
                settled_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE,
                FOREIGN KEY (shop_id) REFERENCES partner_shops(id)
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
                resolved_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS warranty_claims (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL,
                user_id INTEGER,
                issue_description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'SUBMITTED',
                admin_note TEXT DEFAULT '',
                resolved_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS ads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                badge TEXT NOT NULL,
                title TEXT NOT NULL,
                subtitle TEXT NOT NULL,
                cta_text TEXT NOT NULL DEFAULT 'Book Now',
                target_filter TEXT NOT NULL DEFAULT 'all',
                bg_style TEXT NOT NULL DEFAULT 'slate',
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

            CREATE TABLE IF NOT EXISTS media_files (
                filename TEXT PRIMARY KEY,
                mime_type TEXT NOT NULL,
                data_b64 TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS password_reset_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                phone TEXT NOT NULL,
                code_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0,
                issued_by_admin_id INTEGER,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS workshop_commission_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                shop_id INTEGER NOT NULL,
                amount INTEGER NOT NULL,
                payment_method TEXT NOT NULL DEFAULT 'bKash',
                reference TEXT DEFAULT '',
                note TEXT DEFAULT '',
                recorded_by_admin_id INTEGER,
                created_at TEXT NOT NULL,
                FOREIGN KEY (shop_id) REFERENCES partner_shops(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS email_otp_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL,
                purpose TEXT NOT NULL DEFAULT 'verify',
                code_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS vehicle_handovers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL UNIQUE,
                shop_id INTEGER NOT NULL,
                odometer_km INTEGER,
                fuel_level TEXT DEFAULT '',
                existing_damage TEXT DEFAULT '',
                visible_condition TEXT DEFAULT '',
                accessories_keys TEXT DEFAULT '',
                test_drive_authorized INTEGER NOT NULL DEFAULT 0,
                customer_acknowledged INTEGER NOT NULL DEFAULT 0,
                customer_acknowledged_at TEXT DEFAULT '',
                handover_photo_paths_json TEXT DEFAULT '[]',
                return_odometer_km INTEGER,
                return_condition TEXT DEFAULT '',
                returned_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE,
                FOREIGN KEY (shop_id) REFERENCES partner_shops(id)
            );

            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                role TEXT NOT NULL DEFAULT 'customer',
                shop_id INTEGER,
                booking_code TEXT DEFAULT '',
                category TEXT NOT NULL DEFAULT 'booking',
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS blocked_phones (
                phone TEXT PRIMARY KEY,
                reason TEXT DEFAULT '',
                blocked_by_admin_id INTEGER,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS booking_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL,
                sender_user_id INTEGER,
                sender_role TEXT NOT NULL,
                sender_name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
            );
            """
        )

        # Safe column migrations for existing databases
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
            ("email_verified", "INTEGER NOT NULL DEFAULT 0"),
            ("phone_verified", "INTEGER NOT NULL DEFAULT 0"),
            ("saved_addresses_json", "TEXT DEFAULT '[]'"),
        ])
        ensure_columns(conn, "email_otp_codes", [
            ("attempts", "INTEGER NOT NULL DEFAULT 0"),
        ])
        ensure_columns(conn, "password_reset_codes", [
            ("attempts", "INTEGER NOT NULL DEFAULT 0"),
        ])
        ensure_columns(conn, "vehicle_profiles", [
            ("odometer_km", "INTEGER DEFAULT 0"),
            ("photo_path", "TEXT DEFAULT ''"),
            ("fuel_type", "TEXT DEFAULT ''"),
            ("transmission", "TEXT DEFAULT ''"),
            ("engine_cc", "TEXT DEFAULT ''"),
            ("specs_json", "TEXT DEFAULT '{}'"),
            ("next_oil_km", "INTEGER DEFAULT 0"),
            ("tax_token_expiry", "TEXT DEFAULT ''"),
            ("fitness_expiry", "TEXT DEFAULT ''"),
        ])
        ensure_columns(conn, "partner_shops", [
            ("username", "TEXT DEFAULT ''"),
            ("password", "TEXT DEFAULT ''"),
            ("lat", "REAL DEFAULT 23.8191"),
            ("lng", "REAL DEFAULT 90.4368"),
            ("is_online", "INTEGER NOT NULL DEFAULT 0"),
            ("services_json", "TEXT DEFAULT '[]'"),
            ("capabilities_json", "TEXT DEFAULT '[\"general_repair\",\"battery_electrical\",\"tire_puncture\",\"brake_clutch\",\"ac_cooling\",\"obd_diagnostics\"]'"),
            ("is_suspended", "INTEGER NOT NULL DEFAULT 0"),
            ("verification_status", "TEXT NOT NULL DEFAULT 'UNVERIFIED'"),
            ("verification_doc_note", "TEXT DEFAULT ''"),
            ("commission_rate_pct", "INTEGER NOT NULL DEFAULT 10"),
            ("commission_paused", "INTEGER NOT NULL DEFAULT 0"),
            ("bio", "TEXT DEFAULT ''"),
            ("avg_eta_mins", "INTEGER NOT NULL DEFAULT 35"),
            ("supports_sos", "INTEGER NOT NULL DEFAULT 1"),
            ("supports_home", "INTEGER NOT NULL DEFAULT 1"),
            ("supports_in_workshop", "INTEGER NOT NULL DEFAULT 1"),
            ("logo_path", "TEXT DEFAULT ''"),
            ("cover_path", "TEXT DEFAULT ''"),
            ("gallery_json", "TEXT DEFAULT '[]'"),
            ("operating_hours", "TEXT DEFAULT '8:00 AM - 11:00 PM'"),
            ("holidays_json", "TEXT DEFAULT '[]'"),
            ("max_active_jobs", "INTEGER NOT NULL DEFAULT 5"),
            ("mechanics_json", "TEXT DEFAULT '[]'"),
            ("service_areas_json", "TEXT DEFAULT '[]'"),
            ("custom_pricing_json", "TEXT DEFAULT '{}'"),
            ("response_window_mins", "INTEGER NOT NULL DEFAULT 10"),
            ("commission_rate_override", "REAL"),
            ("allow_custom_pricing", "INTEGER NOT NULL DEFAULT 0"),
            ("snooze_until", "TEXT DEFAULT ''"),
            ("license_photo_path", "TEXT DEFAULT ''"),
            ("bkash_number", "TEXT DEFAULT ''"),
            ("nagad_number", "TEXT DEFAULT ''"),
        ])
        ensure_columns(conn, "service_catalog", [
            ("image_path", "TEXT DEFAULT ''"),
            ("required_capability", "TEXT DEFAULT 'general_repair'"),
            ("display_order", "INTEGER NOT NULL DEFAULT 100"),
        ])
        ensure_columns(conn, "bookings", [
            ("user_id", "INTEGER"),
            ("vehicle_profile_id", "INTEGER"),
            ("service_id", "TEXT DEFAULT ''"),
            ("booking_type", "TEXT NOT NULL DEFAULT 'specific_issues'"),
            ("client_request_id", "TEXT DEFAULT ''"),
            ("tracking_secret", "TEXT DEFAULT ''"),
            ("otp_attempts", "INTEGER NOT NULL DEFAULT 0"),
            ("otp_verified", "INTEGER NOT NULL DEFAULT 0"),
            ("otp_used", "INTEGER NOT NULL DEFAULT 0"),
            ("vehicle_plate", "TEXT DEFAULT ''"),
            ("odometer_km", "INTEGER"),
            ("reported_symptoms_json", "TEXT DEFAULT '[]'"),
            ("inspection_findings", "TEXT DEFAULT ''"),
            ("additional_problems", "TEXT DEFAULT ''"),
            ("completion_notes", "TEXT DEFAULT ''"),
            ("landmark", "TEXT DEFAULT ''"),
            ("before_photo_path", "TEXT DEFAULT ''"),
            ("after_photo_path", "TEXT DEFAULT ''"),
            ("current_quote_version", "INTEGER NOT NULL DEFAULT 1"),
            ("diagnosis_fee", "INTEGER NOT NULL DEFAULT 0"),
            ("additional_visit_fee", "INTEGER NOT NULL DEFAULT 0"),
            ("service_issue_price", "INTEGER NOT NULL DEFAULT 0"),
            ("inspection_charge", "INTEGER NOT NULL DEFAULT 0"),
            ("other_charges", "INTEGER NOT NULL DEFAULT 0"),
            ("voucher_code", "TEXT DEFAULT ''"),
            ("voucher_discount", "INTEGER NOT NULL DEFAULT 0"),
            ("membership_discount", "INTEGER NOT NULL DEFAULT 0"),
            ("membership_free_visit_used", "INTEGER NOT NULL DEFAULT 0"),
            ("repair_status", "TEXT NOT NULL DEFAULT 'NOT_STARTED'"),
            ("workshop_cash_received", "INTEGER NOT NULL DEFAULT 0"),
            ("assigned_technician_id", "INTEGER"),
            ("accepted_at", "TEXT DEFAULT ''"),
            ("completed_repair_at", "TEXT DEFAULT ''"),
            ("invoice_number", "TEXT DEFAULT ''"),
            ("warranty_days", "INTEGER NOT NULL DEFAULT 3"),
            ("warranty_expires_at", "TEXT DEFAULT ''"),
            ("warranty_terms", "TEXT DEFAULT ''"),
            ("rating_score", "INTEGER"),
            ("rating_comment", "TEXT DEFAULT ''"),
            ("rated_at", "TEXT DEFAULT ''"),
            ("is_review_public", "INTEGER NOT NULL DEFAULT 1"),
            ("bill_condition_accepted", "INTEGER NOT NULL DEFAULT 0"),
            ("booking_source", "TEXT NOT NULL DEFAULT 'WEB'"),
            ("whatsapp_phone", "TEXT DEFAULT ''"),
            ("preferred_shop_id", "INTEGER"),
            ("marketplace_disclaimer_accepted", "INTEGER NOT NULL DEFAULT 0"),
            ("sos_response_deadline", "TEXT DEFAULT ''"),
            ("rejected_shop_ids_json", "TEXT DEFAULT '[]'"),
            ("rejection_reason", "TEXT DEFAULT ''"),
            ("proposed_date", "TEXT DEFAULT ''"),
            ("proposed_slot", "TEXT DEFAULT ''"),
            ("proposal_note", "TEXT DEFAULT ''"),
            ("appointment_status", "TEXT DEFAULT ''"),
            ("commission_rate_snapshot", "REAL"),
            ("commission_base_snapshot", "TEXT DEFAULT ''"),
            ("workshop_reply", "TEXT DEFAULT ''"),
            ("workshop_replied_at", "TEXT DEFAULT ''"),
            ("payment_receiver", "TEXT NOT NULL DEFAULT 'WORKSHOP'"),
            ("parts_supplied_by", "TEXT NOT NULL DEFAULT 'WORKSHOP'"),
            ("old_parts_returned", "INTEGER NOT NULL DEFAULT 0"),
            ("transferred_to_workshop", "INTEGER NOT NULL DEFAULT 0"),
            ("customer_issue_flag", "TEXT DEFAULT ''"),
        ])
        ensure_columns(conn, "quotation_versions", [
            ("diagnosis_fee", "INTEGER NOT NULL DEFAULT 0"),
            ("additional_visit_fee", "INTEGER NOT NULL DEFAULT 0"),
            ("customer_consent_accepted", "INTEGER NOT NULL DEFAULT 0"),
        ])
        ensure_columns(conn, "quotation_items", [
            ("quantity", "INTEGER NOT NULL DEFAULT 1"),
            ("unit_price", "INTEGER NOT NULL DEFAULT 0"),
        ])
        ensure_columns(conn, "vouchers", [
            ("usage_limit", "INTEGER NOT NULL DEFAULT 0"),
            ("per_user_limit", "INTEGER NOT NULL DEFAULT 1"),
            ("used_count", "INTEGER NOT NULL DEFAULT 0"),
            ("min_bill", "INTEGER NOT NULL DEFAULT 0"),
            ("expires_at", "TEXT DEFAULT ''"),
        ])

        conn.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_bookings_status ON bookings(status);
            CREATE INDEX IF NOT EXISTS idx_bookings_user ON bookings(user_id);
            CREATE INDEX IF NOT EXISTS idx_bookings_shop ON bookings(assigned_shop_id);
            CREATE INDEX IF NOT EXISTS idx_issues_booking ON booking_issues(booking_id);
            CREATE INDEX IF NOT EXISTS idx_diag_booking ON diagnosis_reports(booking_id);
            CREATE INDEX IF NOT EXISTS idx_secvisit_booking ON additional_visit_requests(booking_id);
            CREATE INDEX IF NOT EXISTS idx_quotes_booking ON quotation_versions(booking_id);
            CREATE INDEX IF NOT EXISTS idx_hist_booking ON booking_status_history(booking_id);
            CREATE INDEX IF NOT EXISTS idx_photos_booking ON work_photos(booking_id);
            CREATE INDEX IF NOT EXISTS idx_memsub_user ON membership_subscriptions(user_id);
            CREATE INDEX IF NOT EXISTS idx_bookings_phone ON bookings(customer_phone);
            CREATE INDEX IF NOT EXISTS idx_bookings_pref_shop ON bookings(preferred_shop_id);
            CREATE INDEX IF NOT EXISTS idx_users_phone ON users(phone);
            CREATE INDEX IF NOT EXISTS idx_sessions_exp ON sessions(expires_at);
            CREATE INDEX IF NOT EXISTS idx_commpay_shop ON workshop_commission_payments(shop_id);
            CREATE INDEX IF NOT EXISTS idx_handover_booking ON vehicle_handovers(booking_id);
            CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(user_id, is_read);
            CREATE INDEX IF NOT EXISTS idx_notif_shop ON notifications(shop_id, is_read);
            CREATE INDEX IF NOT EXISTS idx_bmsg_booking ON booking_messages(booking_id);
            CREATE INDEX IF NOT EXISTS idx_qitems_qv ON quotation_items(quotation_version_id);
            CREATE INDEX IF NOT EXISTS idx_payments_booking ON payments(booking_id);
            CREATE INDEX IF NOT EXISTS idx_complaints_booking ON complaints(booking_id);
            CREATE INDEX IF NOT EXISTS idx_wclaims_booking ON warranty_claims(booking_id);
            CREATE INDEX IF NOT EXISTS idx_bookings_created ON bookings(created_at);
            """
        )

        # Clean up expired sessions & used/expired reset codes on startup
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now_iso(),))
        conn.execute("DELETE FROM password_reset_codes WHERE used = 1 OR expires_at < ?", (now_iso(),))
        conn.execute("DELETE FROM email_otp_codes WHERE used = 1 OR expires_at < ?", (now_iso(),))

        # Enforce 3-Portal Architecture: disable any legacy technician logins & sessions
        conn.execute("DELETE FROM sessions WHERE role NOT IN ('customer', 'workshop', 'admin')")
        conn.execute("UPDATE users SET role = 'customer', is_suspended = 1 WHERE role = 'technician'")

        # Migrate legacy plaintext passwords in users table to scrypt hashes safely
        for u in conn.execute("SELECT id, password, password_hash, phone FROM users").fetchall():
            if not u["password_hash"] and u["password"]:
                conn.execute("UPDATE users SET password_hash = ?, password = '' WHERE id = ?", (hash_password(u["password"]), u["id"]))
            elif u["password"]:
                conn.execute("UPDATE users SET password = '' WHERE id = ?", (u["id"],))
            norm_p, err_p = validate_bd_phone(u["phone"])
            if not err_p and norm_p != u["phone"]:
                conn.execute("UPDATE users SET phone = ? WHERE id = ?", (norm_p, u["id"]))

        # Seed default platform settings
        if not conn.execute("SELECT 1 FROM platform_settings WHERE key = 'visit_fees'").fetchone():
            set_setting(conn, "visit_fees", DEFAULT_VISIT_FEES)
        if not conn.execute("SELECT 1 FROM platform_settings WHERE key = 'diagnosis_config'").fetchone():
            set_setting(conn, "diagnosis_config", DEFAULT_DIAGNOSIS_CONFIG)
        if not conn.execute("SELECT 1 FROM platform_settings WHERE key = 'membership_plans'").fetchone():
            set_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)
        else:
            cur_plans = get_setting(conn, "membership_plans", DEFAULT_MEMBERSHIP_PLANS)
            if isinstance(cur_plans, dict) and "platinum" not in cur_plans:
                cur_plans["platinum"] = dict(DEFAULT_MEMBERSHIP_PLANS["platinum"])
                set_setting(conn, "membership_plans", cur_plans)
        if not conn.execute("SELECT 1 FROM platform_settings WHERE key = 'whatsapp_business_phone'").fetchone():
            set_setting(conn, "whatsapp_business_phone", DEFAULT_WHATSAPP_PHONE)
        if not conn.execute("SELECT 1 FROM platform_settings WHERE key = 'commission_config'").fetchone():
            set_setting(conn, "commission_config", DEFAULT_COMMISSION_CONFIG)

        # Seed / update service catalog (preserving admin edits on existing IDs)
        needs_cap_backfill = not conn.execute("SELECT 1 FROM platform_settings WHERE key = 'catalog_cap_backfill_v1'").fetchone()
        for row in DEFAULT_SERVICE_CATALOG:
            sid, veh, clbl, title, title_bn, desc, desc_bn, price, feat, tag, acc, icon, wdays, preq, cap, dord = row
            if not conn.execute("SELECT 1 FROM service_catalog WHERE id = ?", (sid,)).fetchone():
                conn.execute(
                    """
                    INSERT INTO service_catalog
                    (id, vehicle, category_label, title, title_bn, description, description_bn, price, featured, tag, accent, icon, required_capability, display_order, warranty_days, photos_required, is_active)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    (sid, veh, clbl, title, title_bn, desc, desc_bn, price, feat, tag, acc, icon, cap, dord, wdays, preq),
                )
            elif needs_cap_backfill:
                # One-time backfill of capability/display order on legacy rows that only received column defaults
                conn.execute(
                    "UPDATE service_catalog SET required_capability = ? WHERE id = ? AND (required_capability IS NULL OR required_capability = '' OR (required_capability = 'general_repair' AND ? != 'general_repair'))",
                    (cap, sid, cap),
                )
                conn.execute(
                    "UPDATE service_catalog SET display_order = ? WHERE id = ? AND display_order = 100",
                    (dord, sid),
                )
        if needs_cap_backfill:
            set_setting(conn, "catalog_cap_backfill_v1", True)

        # Seed partner workshops ONLY in local dev (or explicit SEED_DEMO=1) to avoid weak default credentials in production
        is_prod = bool(os.environ.get("RENDER") or os.environ.get("RENDER_EXTERNAL_URL"))
        allow_demo_seed = (not is_prod) or (os.environ.get("SEED_DEMO") == "1")
        if allow_demo_seed and conn.execute("SELECT COUNT(*) FROM partner_shops").fetchone()[0] == 0:
            t = now_iso()
            all_caps = json.dumps(ALL_WORKSHOP_CAPABILITIES)
            bike_caps = json.dumps(["general_repair", "battery_electrical", "tire_puncture", "brake_clutch"])
            shop_seeds = [
                ("AutoTrust Service Point", "Mahmudul Hasan", "01712340911", "bashundhara", "Block F, Bashundhara R/A", 1, 1, 1, 1, 1, all_caps, "VERIFIED", 23.8191, 90.4368, "shop1"),
                ("300ft Rapid Moto & Car Rescue", "Kamrul Islam", "01819552210", "300ft", "300 Feet Purbachal Express Corridor", 1, 1, 1, 1, 0, all_caps, "VERIFIED", 23.8286, 90.4570, "shop2"),
                ("Madani 100ft Auto Care", "Ruhul Amin", "01911883322", "100ft", "100 Feet Madani Avenue, Vatara", 1, 1, 0, 1, 1, bike_caps, "VERIFIED", 23.7984, 90.4426, "shop3"),
                ("Dhanmondi Prime Garage", "Tariqul Alam", "01677990011", "dhanmondi", "Road 27, Dhanmondi", 1, 1, 0, 0, 1, all_caps, "VERIFIED", 23.7461, 90.3742, "shop4"),
            ]
            for sname, oname, ph, zn, addr, scar, sbike, ssos, shome, sws, caps, vstat, lt, lg, uname in shop_seeds:
                cur = conn.execute(
                    """
                    INSERT INTO partner_shops
                    (shop_name, owner_name, phone, zone, address, supports_car, supports_bike,
                     supports_sos, supports_home, supports_in_workshop, capabilities_json,
                     is_available, is_online, is_suspended, verification_status, payout_account, lat, lng, username, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, 0, ?, 'bKash / Bank', ?, ?, ?, ?)
                    """,
                    (sname, oname, ph, zn, addr, scar, sbike, ssos, shome, sws, caps, vstat, lt, lg, uname, t),
                )
                sid = cur.lastrowid
                conn.execute(
                    "INSERT INTO users (name, phone, username, password_hash, role, shop_id, membership_plan, created_at) VALUES (?, ?, ?, ?, 'workshop', ?, 'free', ?)",
                    (oname, ph, uname, hash_password("mech123"), sid, t),
                )
        else:
            existing_shops = conn.execute("SELECT * FROM partner_shops ORDER BY id ASC").fetchall()
            for idx, sh in enumerate(existing_shops, start=1):
                if sh["lat"] is None or sh["lng"] is None:
                    z_lat, z_lng = ZONE_COORDS.get(sh["zone"], (23.8191, 90.4368))
                    conn.execute("UPDATE partner_shops SET lat = ?, lng = ? WHERE id = ?", (z_lat, z_lng, sh["id"]))
                if not sh["capabilities_json"]:
                    conn.execute("UPDATE partner_shops SET capabilities_json = ? WHERE id = ?", (json.dumps(ALL_WORKSHOP_CAPABILITIES), sh["id"]))
                norm_sp, sp_err = validate_bd_phone(sh["phone"])
                if not sp_err and norm_sp != sh["phone"]:
                    conn.execute("UPDATE partner_shops SET phone = ? WHERE id = ?", (norm_sp, sh["id"]))
                ws_username = (sh["username"] or f"shop{idx}").lower()
                if not conn.execute("SELECT id FROM users WHERE shop_id = ? AND role = 'workshop'", (sh["id"],)).fetchone():
                    if not conn.execute("SELECT id FROM users WHERE LOWER(username) = ?", (ws_username,)).fetchone():
                        conn.execute(
                            "INSERT INTO users (name, phone, username, password_hash, role, shop_id, membership_plan, created_at) VALUES (?, ?, ?, ?, 'workshop', ?, 'free', ?)",
                            (sh["owner_name"], norm_sp or sh["phone"], ws_username, hash_password(sh["password"] or "mech123"), sh["id"], now_iso()),
                        )
                if sh["password"]:
                    conn.execute("UPDATE partner_shops SET password = '' WHERE id = ?", (sh["id"],))

        # Seed local-only dev Admin account if NOT on Render and ADMIN_PASS env var is unset
        env_admin_pass = os.environ.get("ADMIN_PASS", "").strip()
        if not is_prod and not env_admin_pass and not conn.execute("SELECT id FROM users WHERE role = 'admin'").fetchone():
            t = now_iso()
            conn.execute(
                """
                INSERT INTO users (name, phone, email, username, password_hash, role, shop_id, membership_plan, created_at)
                VALUES ('MECH Operations Admin', '01700000000', 'admin@mechbd.com', 'admin', ?, 'admin', NULL, 'free', ?)
                """,
                (hash_password("admin123"), t),
            )
        elif is_prod and env_admin_pass:
            # In production, enforce ADMIN_PASS env var exclusively and remove any stale weak DB admin row
            conn.execute("DELETE FROM users WHERE LOWER(username) = 'admin' AND role = 'admin'")

        # Seed demo customer ONLY in local dev (or explicit SEED_DEMO=1)
        if allow_demo_seed and not conn.execute("SELECT id FROM users WHERE role = 'customer' AND is_suspended = 0").fetchone():
            t = now_iso()
            exp = (dhaka_now() + timedelta(days=30)).isoformat(timespec="seconds")
            conn.execute(
                """
                INSERT INTO users (name, phone, email, default_zone, default_address, default_landmark, username, password_hash, role, shop_id, membership_plan, membership_since, membership_expires_at, created_at)
                VALUES (?, ?, ?, 'bashundhara', 'House 14, Road 6, Block C, Bashundhara R/A', 'Near Evercare Gate', ?, ?, 'customer', NULL, 'silver', ?, ?, ?)
                """,
                ("Tanvir Ahmed", "01715550112", "tanvir.ahmed@gmail.com", "customer1", hash_password("mech123"), t, exp, t),
            )
            cust_id = conn.execute("SELECT id FROM users WHERE username = 'customer1'").fetchone()["id"]
            conn.execute(
                "INSERT INTO vehicle_profiles (user_id, vehicle_type, brand_model, plate_number, year, odometer_km, notes, created_at) VALUES (?, 'car', 'Toyota Premio', 'DM-GA-23-4512', '2016', 64200, 'Silver Sedan', ?)",
                (cust_id, t),
            )
            conn.execute(
                "INSERT INTO vehicle_profiles (user_id, vehicle_type, brand_model, plate_number, year, odometer_km, notes, created_at) VALUES (?, 'bike', 'Yamaha FZ-S V3', 'DM-LA-19-8821', '2022', 14800, 'Commuter Motorcycle', ?)",
                (cust_id, t),
            )

        # Seed vouchers
        if conn.execute("SELECT COUNT(*) FROM vouchers").fetchone()[0] == 0:
            t = now_iso()
            exp = (dhaka_now() + timedelta(days=90)).strftime("%Y-%m-%d")
            conn.executemany(
                "INSERT INTO vouchers (code, discount_type, discount_value, max_discount, usage_limit, per_user_limit, used_count, min_bill, expires_at, description, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, 1, ?)",
                [
                    ("MECH50", "flat", 50, 50, 200, 2, 200, exp, "৳50 instant off (min bill ৳200)", t),
                    ("MECH10", "percent", 10, 300, 100, 1, 300, exp, "10% off up to ৳300 (min bill ৳300)", t),
                    ("FIRST100", "flat", 100, 100, 50, 1, 400, exp, "৳100 first-time discount (min bill ৳400)", t),
                ],
            )

        # Seed homepage announcements
        if conn.execute("SELECT COUNT(*) FROM ads").fetchone()[0] == 0:
            t = now_iso()
            conn.executemany(
                "INSERT INTO ads (badge, title, subtitle, cta_text, target_filter, bg_style, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                [
                    ("DHAKA SERVICE AREAS", "Bashundhara R/A, 300ft, 100ft & Dhanmondi — 8:00 AM to 11:00 PM", "Verified partner workshops, upfront diagnosis & multi-problem estimates, and 4-digit OTP completion verification.", "Book a Service", "all", "slate", t),
                    ("DIAGNOSIS FIRST", "Not sure what is wrong with your vehicle? Book a preliminary inspection", "Transparent visit and inspection charge with documented findings before you commit to any repair.", "Book Diagnosis", "diagnosis", "orange", t),
                ],
            )

        # Migrate legacy bookings safely (status, payment_status, repair_status, booking_issues, quotation_versions)
        cust_row = conn.execute("SELECT id FROM users WHERE username = 'customer1'").fetchone()
        cust_id = cust_row["id"] if cust_row else None
        for p_row in conn.execute("SELECT id, status FROM payments").fetchall():
            if p_row["status"] in LEGACY_PAYMENT_MAP:
                conn.execute("UPDATE payments SET status = ? WHERE id = ?", (LEGACY_PAYMENT_MAP[p_row["status"]], p_row["id"]))

        for b in conn.execute("SELECT * FROM bookings ORDER BY id ASC").fetchall():
            updates = {}
            norm_cp, cp_err = validate_bd_phone(b["customer_phone"])
            if not cp_err and norm_cp != b["customer_phone"]:
                updates["customer_phone"] = norm_cp

            if b["status"] in LEGACY_STATUS_MAP:
                updates["status"] = LEGACY_STATUS_MAP[b["status"]]
            if b["payment_status"] in LEGACY_PAYMENT_MAP:
                updates["payment_status"] = LEGACY_PAYMENT_MAP[b["payment_status"]]

            eff_status = updates.get("status", b["status"])
            eff_pay = updates.get("payment_status", b["payment_status"])
            if not b["repair_status"] or b["repair_status"] == "NOT_STARTED":
                if eff_status == "COMPLETED" or b["otp_verified"]:
                    updates["repair_status"] = "REPAIR_COMPLETED"
                    if eff_status not in ("COMPLETED", "CANCELLED", "DISPUTED", "CLOSED_WITHOUT_REPAIR") and eff_pay != "PAID":
                        updates["status"] = "REPAIR_COMPLETED"
                elif eff_status == "ACCEPTED":
                    updates["repair_status"] = "ACCEPTED"
                elif eff_status == "AWAITING_CUSTOMER_APPROVAL":
                    updates["repair_status"] = "QUOTE_PENDING"
                elif eff_status == "IN_PROGRESS":
                    updates["repair_status"] = "REPAIR_IN_PROGRESS"

            if b["otp_verified"] and not b["otp_used"]:
                updates["otp_used"] = 1

            if not b["tracking_secret"]:
                updates["tracking_secret"] = secrets.token_hex(12)
            if not b["invoice_number"]:
                updates["invoice_number"] = f"INV-{b['booking_code']}"
            if b["quote_status"] in ("none", ""):
                updates["quote_status"] = "ESTIMATE"
            elif b["quote_status"] == "pending":
                updates["quote_status"] = "PENDING_CUSTOMER"
            elif b["quote_status"] == "approved":
                updates["quote_status"] = "APPROVED"
            if not b["user_id"] and cust_id and normalize_phone(b["customer_phone"]) == "01715550112":
                updates["user_id"] = cust_id

            if updates:
                set_sql = ", ".join(f"{k} = ?" for k in updates.keys())
                conn.execute(f"UPDATE bookings SET {set_sql} WHERE id = ?", list(updates.values()) + [b["id"]])

            # Backfill booking_issues snapshot for legacy single-issue bookings
            if not conn.execute("SELECT 1 FROM booking_issues WHERE booking_id = ?", (b["id"],)).fetchone():
                conn.execute(
                    """
                    INSERT INTO booking_issues (booking_id, problem_id, problem_name_snapshot, problem_name_bn_snapshot, customer_description, estimated_price_snapshot, created_at)
                    VALUES (?, ?, ?, '', ?, ?, ?)
                    """,
                    (
                        b["id"],
                        b["service_id"] or "legacy-issue",
                        b["issue_category"] or "General Service",
                        b["issue_notes"] or "",
                        int(b["service_issue_price"] or b["labor_cost"] or 0),
                        b["created_at"],
                    ),
                )

            # Ensure initial quotation version V1 exists
            if not conn.execute("SELECT id FROM quotation_versions WHERE booking_id = ?", (b["id"],)).fetchone():
                total = max(
                    0,
                    int(b["visit_fee"] or 0)
                    + int(b["diagnosis_fee"] or 0)
                    + int(b["parts_cost"] or 0)
                    + int(b["labor_cost"] or 0)
                    - int(b["membership_discount"] or 0)
                    - int(b["voucher_discount"] or 0),
                )
                q_stat = updates.get("quote_status", b["quote_status"])
                conn.execute(
                    """
                    INSERT INTO quotation_versions
                    (booking_id, version_num, previous_total, visit_fee, diagnosis_fee, additional_visit_fee, parts_cost, labor_cost, inspection_charge, other_charges,
                     membership_discount, voucher_discount, new_total, reason, status, created_by_role, created_by_name, created_at)
                    VALUES (?, 1, 0, ?, ?, 0, ?, ?, 0, 0, ?, ?, ?, ?, ?, 'system', 'Initial Estimate', ?)
                    """,
                    (
                        b["id"], b["visit_fee"], b["diagnosis_fee"] or 0, b["parts_cost"], b["labor_cost"],
                        b["membership_discount"] or 0, b["voucher_discount"] or 0,
                        total, b["quote_note"] or "Initial service estimate",
                        q_stat if q_stat in ("ESTIMATE", "PENDING_CUSTOMER", "APPROVED", "REJECTED") else "ESTIMATE",
                        b["created_at"],
                    ),
                )

            if not conn.execute("SELECT id FROM booking_status_history WHERE booking_id = ?", (b["id"],)).fetchone():
                final_st = updates.get("status", b["status"])
                conn.execute(
                    """
                    INSERT INTO booking_status_history (booking_id, from_status, to_status, changed_by_role, changed_by_name, note, created_at)
                    VALUES (?, '', ?, 'system', 'System Migration', 'Initial status recorded', ?)
                    """,
                    (b["id"], final_st, b["created_at"]),
                )


        # Restrict database file permissions on POSIX hosts (Linux/Render)
        if os.name != "nt" and os.path.exists(DB_PATH):
            try:
                os.chmod(DB_PATH, 0o600)
            except OSError:
                pass


def store_media_file(filename, mime_type, raw_bytes):
    """Persist uploaded media bytes in the database so images survive ephemeral disk restarts."""
    import base64
    from django.conf import settings as dj_settings
    b64 = base64.b64encode(raw_bytes).decode("ascii")
    if dj_settings.configured:
        from core.models import MediaFile
        MediaFile.objects.update_or_create(
            filename=filename,
            defaults={"mime_type": mime_type, "data_b64": b64, "created_at": now_iso()},
        )
        return
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO media_files (filename, mime_type, data_b64, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(filename) DO UPDATE SET mime_type = excluded.mime_type, data_b64 = excluded.data_b64",
            (filename, mime_type, b64, now_iso()),
        )


def load_media_file(filename):
    """Fetch persisted media bytes from DB if missing from local disk (ephemeral Render fallback)."""
    import base64
    from django.conf import settings as dj_settings
    if dj_settings.configured:
        from core.models import MediaFile
        row = MediaFile.objects.filter(filename=filename).values("mime_type", "data_b64").first()
        if not row:
            return None, None
        return row["mime_type"], base64.b64decode(row["data_b64"])
    with get_conn() as conn:
        row = conn.execute("SELECT mime_type, data_b64 FROM media_files WHERE filename = ?", (filename,)).fetchone()
        if not row:
            return None, None
        return row["mime_type"], base64.b64decode(row["data_b64"])


def build_backup_zip_bytes():
    """Safely export SQLite or PostgreSQL database + uploads directory to an in-memory ZIP archive."""
    buf = io.BytesIO()
    if USE_POSTGRES:
        tables = [
            "platform_settings", "users", "vehicle_profiles", "partner_shops", "service_catalog",
            "bookings", "booking_issues", "diagnosis_reports", "additional_visit_requests",
            "booking_status_history", "quotation_versions", "quotation_items", "work_photos",
            "payments", "refunds", "workshop_settlements", "workshop_commission_payments",
            "complaints", "warranty_claims", "vehicle_handovers", "notifications",
            "blocked_phones", "booking_messages",
            "ads", "vouchers", "voucher_redemptions",
            "membership_subscriptions", "audit_logs",
        ]
        snapshot = {"exported_at": now_iso(), "engine": "postgresql", "tables": {}}
        with get_conn() as conn:
            for tbl in tables:
                snapshot["tables"][tbl] = [dict(r) for r in conn.execute(f"SELECT * FROM {tbl}").fetchall()]
            media_rows = conn.execute("SELECT filename, data_b64 FROM media_files").fetchall()
        import base64
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("postgres_backup.json", json.dumps(snapshot, ensure_ascii=False, indent=2, default=str))
            for mr in media_rows:
                zf.writestr(os.path.join("uploads", mr["filename"]), base64.b64decode(mr["data_b64"]))
        return buf.getvalue()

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
