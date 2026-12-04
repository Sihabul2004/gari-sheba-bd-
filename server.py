import base64
import json
import math
import os
import random
import re
import secrets
import sqlite3
import urllib.parse
from datetime import datetime
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PUBLIC_DIR = os.path.join(BASE_DIR, "public")
DATA_DIR = os.environ.get("DATA_DIR", BASE_DIR)
UPLOADS_DIR = os.path.join(DATA_DIR, "uploads")
DB_PATH = os.path.join(DATA_DIR, "data.db")
ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "")

# In-memory session store: token -> {"role": ..., "user_id": int|None, "shop_id": int|None, "username": str, "created": iso_str}
SESSIONS = {}

VISIT_FEES = {
    "home": {"car": 400, "bike": 250},
    "roadside": {"car": 600, "bike": 350},
    "in_workshop": {"car": 0, "bike": 0},
}

MEMBERSHIP_PLANS = {
    "free": {
        "id": "free",
        "name": "Basic (Free)",
        "price": 0,
        "period": "Forever",
        "discount_pct": 0,
        "free_visits": 0,
        "perks": ["Standard visit & repair fees", "4-digit OTP completion safety", "Live billing & photo tracking"],
    },
    "silver": {
        "id": "silver",
        "name": "Mech Silver Rider",
        "price": 299,
        "period": "month",
        "discount_pct": 10,
        "free_visits": 1,
        "perks": ["10% off service & labor charges", "1 free Home/Roadside visit fee/month", "Priority 25 km workshop dispatch"],
    },
    "gold": {
        "id": "gold",
        "name": "Mech Gold Care",
        "price": 699,
        "period": "month",
        "discount_pct": 20,
        "free_visits": 3,
        "perks": ["20% off service & labor charges", "3 free Home/Roadside visit fees/month", "Free AC/Battery seasonal checkup & 14-day warranty"],
    },
}

ZONE_COORDS = {
    "bashundhara": (23.8223, 90.4257),
    "dhanmondi": (23.7461, 90.3742),
}

VALID_ZONES = {"bashundhara", "dhanmondi"}
VALID_MODES = {"home", "roadside", "in_workshop"}
VALID_VEHICLES = {"car", "bike"}
VALID_ROLES = {"customer", "workshop", "admin"}
VALID_STATUSES = {
    "pending",
    "confirmed",
    "dispatched",
    "quote_pending",
    "quote_approved",
    "in_shop",
    "completed",
    "cancelled",
}

SERVICE_CATALOG = [
    {
        "id": "bike-puncture",
        "vehicle": "bike",
        "category_label": "Bike Service",
        "title": "Flat Tire / Puncture Repair",
        "title_bn": "বাইক চাকা পাংচার ও টিউব/টিউবলেস রিপেয়ার",
        "description": "Tubeless mushroom plug or tube patch, valve check, and portable air pressure refill.",
        "description_bn": "টিউবলেস প্লাগ বা টিউব প্যাচ, ভালভ চেক এবং সঠিক এয়ার প্রেসার রিফিল।",
        "price": 250,
        "featured": True,
        "tag": "Most Taken",
        "accent": "#ea580c",
        "icon": "tire",
    },
    {
        "id": "bike-battery",
        "vehicle": "bike",
        "category_label": "Bike Service",
        "title": "Dead Battery / Self-Start Fix",
        "title_bn": "বাইক ব্যাটারি ডাউন ও সেলফ-স্টার্ট সমস্যা",
        "description": "Jumpstart, terminal cleaning, voltage & charging coil check for bikes & scooters.",
        "description_bn": "জাম্পস্টার্ট, টার্মিনাল পরিষ্কার ও ব্যাটারি চার্জিং ভোল্টেজ পরীক্ষা।",
        "price": 300,
        "featured": True,
        "tag": "Most Taken",
        "accent": "#0284c7",
        "icon": "battery",
    },
    {
        "id": "bike-chain",
        "vehicle": "bike",
        "category_label": "Bike Service",
        "title": "Chain Sprocket Tune & Lube",
        "title_bn": "চেইন স্প্রকেট অ্যাডজাস্টমেন্ট ও লুব্রিকেশন",
        "description": "Chain slack tensioning, sprocket wear check, cleaning, and heavy-duty chain lube.",
        "description_bn": "চেইন টাইট করা, স্প্রকেট যাচাই, ক্লিনিং এবং হেভি-ডিউটি চেইন লুব।",
        "price": 200,
        "featured": False,
        "tag": "Quick Fix",
        "accent": "#0f766e",
        "icon": "chain",
    },
    {
        "id": "bike-clutch",
        "vehicle": "bike",
        "category_label": "Bike Service",
        "title": "Clutch Cable & Free-Play Fix",
        "title_bn": "বাইক ক্লাচ ক্যাবল পরিবর্তন ও ফ্রি-প্লে সেটিং",
        "description": "Snapped or sticky clutch cable replacement, lever lubrication, and smooth gear shifting check.",
        "description_bn": "ছেঁড়া বা শক্ত ক্লাচ ক্যাবল পরিবর্তন, লিভার লুব ও গিয়ার শিফট সেটিং।",
        "price": 350,
        "featured": True,
        "tag": "Popular",
        "accent": "#7c3aed",
        "icon": "clutch",
    },
    {
        "id": "bike-brake",
        "vehicle": "bike",
        "category_label": "Bike Service",
        "title": "Brake Pad & Disc Servicing",
        "title_bn": "ব্রেক প্যাড, সু ও ডিস্ক ব্রেক সার্ভিসিং",
        "description": "Front/rear brake pad inspection, caliper cleaning, drum adjustment, and brake fluid top-up.",
        "description_bn": "ডিস্ক বা ড্রাম ব্রেক ক্লিনিং, অ্যাডজাস্টমেন্ট এবং ব্রেক অয়েল পরীক্ষা।",
        "price": 400,
        "featured": False,
        "tag": "Safety",
        "accent": "#dc2626",
        "icon": "brake",
    },
    {
        "id": "bike-oil",
        "vehicle": "bike",
        "category_label": "Bike Service",
        "title": "Engine Oil & Filter Change",
        "title_bn": "ইঞ্জিন অয়েল ও অয়েল ফিল্টার পরিবর্তন",
        "description": "Full oil drain, strainer/filter cleaning, and fresh synthetic or mineral oil service.",
        "description_bn": "পুরনো অয়েল ড্রেন, ফিল্টার পরিষ্কার ও নতুন ইঞ্জিন অয়েল রিফিল (পার্টস আলাদা)।",
        "price": 450,
        "featured": False,
        "tag": "Maintenance",
        "accent": "#b45309",
        "icon": "oil",
    },
    {
        "id": "bike-spark",
        "vehicle": "bike",
        "category_label": "Bike Service",
        "title": "Engine Won't Start / Spark Plug",
        "title_bn": "ইঞ্জিন স্টার্ট নিচ্ছে না / স্পার্ক প্লাগ",
        "description": "Ignition coil test, spark plug cleaning/replacement, and fuel line diagnostics.",
        "description_bn": "ইগনিশন ও স্পার্ক প্লাগ চেক, প্লাগ পরিষ্কার বা পরিবর্তন এবং ফুয়েল লাইন পরীক্ষা।",
        "price": 320,
        "featured": False,
        "tag": "Diagnostics",
        "accent": "#0369a1",
        "icon": "engine",
    },
    {
        "id": "bike-master",
        "vehicle": "bike",
        "category_label": "Bike Service",
        "title": "Full Bike Master Tune-Up",
        "title_bn": "বাইক কমপ্লিট মাস্টার সার্ভিসিং",
        "description": "Complete 18-point workshop checkup: carburetor/FI cleaning, air filter, brakes, chain & wiring.",
        "description_bn": "কার্বুরেটর/এফআই ক্লিনিং, এয়ার ফিল্টার, ব্রেক, চেইন ও ইলেকট্রিক্যাল চেকআপ।",
        "price": 950,
        "featured": False,
        "tag": "In Workshop",
        "accent": "#232d3b",
        "icon": "wrench",
    },
    {
        "id": "car-battery",
        "vehicle": "car",
        "category_label": "Car Service",
        "title": "Car Dead Battery / Jumpstart",
        "title_bn": "কার ব্যাটারি ডাউন ও জাম্পস্টার্ট",
        "description": "Heavy-duty jumpstart cables, alternator output test, and terminal corrosion cleanup.",
        "description_bn": "হাই-অ্যাম্প জাম্পস্টার্ট, অল্টারনেটর চার্জিং টেস্ট ও টার্মিনাল ক্লিনিং।",
        "price": 500,
        "featured": True,
        "tag": "Most Taken",
        "accent": "#0284c7",
        "icon": "battery",
    },
    {
        "id": "car-tire",
        "vehicle": "car",
        "category_label": "Car Service",
        "title": "Flat Tire / Stepney Swap & Patch",
        "title_bn": "গাড়ির চাকা পরিবর্তন ও পাংচার রিপেয়ার",
        "description": "Hydraulic jack stepney replacement or on-spot tubeless repair & PSI balancing.",
        "description_bn": "হাইড্রোলিক জ্যাক দিয়ে স্টেপনি লাগানো অথবা স্পটেই পাংচার সারানো।",
        "price": 450,
        "featured": True,
        "tag": "Most Taken",
        "accent": "#ea580c",
        "icon": "tire",
    },
    {
        "id": "car-clutch",
        "vehicle": "car",
        "category_label": "Car Service",
        "title": "Clutch Cable / Free-Play & Jerking",
        "title_bn": "কার ক্লাচ ক্যাবল, ফ্রি-প্লে ও জার্কিং সমাধান",
        "description": "Clutch pedal free-play calibration, cable/cylinder check, and pressure plate diagnosis.",
        "description_bn": "ক্লাচ প্যাডেল ফ্রি-প্লে সেটিং, ক্যাবল বা মাস্টার সিলিন্ডার ও প্রেসার প্লেট চেক।",
        "price": 850,
        "featured": True,
        "tag": "Most Taken",
        "accent": "#7c3aed",
        "icon": "clutch",
    },
    {
        "id": "car-overheat",
        "vehicle": "car",
        "category_label": "Car Service",
        "title": "Engine Overheating & Coolant Fix",
        "title_bn": "ইঞ্জিন ওভারহিটিং ও রেডিয়েটর কুল্যান্ট চেক",
        "description": "Radiator hose leak check, thermostat & fan inspection, and coolant air-bleeding.",
        "description_bn": "রেডিয়েটর লিক, ফ্যান ও থার্মোস্ট্যাট পরীক্ষা এবং কুল্যান্ট রিফিল।",
        "price": 900,
        "featured": False,
        "tag": "Emergency",
        "accent": "#dc2626",
        "icon": "coolant",
    },
    {
        "id": "car-brake",
        "vehicle": "car",
        "category_label": "Car Service",
        "title": "Brake Pad, Rotor & ABS Check",
        "title_bn": "কার ব্রেক প্যাড, ডিস্ক ও ব্রেক ফ্লুইড সার্ভিস",
        "description": "Front/rear brake pad servicing, caliper pin greasing, and brake oil bleeding.",
        "description_bn": "চার চাকার ব্রেক প্যাড চেক, ক্যালিপার গ্রীজিং ও ব্রেক অয়েল ব্লিডিং।",
        "price": 1100,
        "featured": False,
        "tag": "Safety",
        "accent": "#b91c1c",
        "icon": "brake",
    },
    {
        "id": "car-ac",
        "vehicle": "car",
        "category_label": "Car Service",
        "title": "Car AC Cooling & Gas Refill",
        "title_bn": "কার এসি কুলিং চেক ও গ্যাস রিফিল",
        "description": "AC compressor pressure test, cabin filter cleaning, condenser wash & R134a gas check.",
        "description_bn": "এসি কম্প্রেসর প্রেসার চেক, কেবিন ফিল্টার ক্লিনিং ও গ্যাস পরীক্ষা।",
        "price": 1200,
        "featured": True,
        "tag": "Most Taken",
        "accent": "#0d9488",
        "icon": "ac",
    },
    {
        "id": "car-engine",
        "vehicle": "car",
        "category_label": "Car Service",
        "title": "Car Won't Start / OBD Scan",
        "title_bn": "গাড়ি স্টার্ট সমস্যা ও ইঞ্জিন ডায়াগনস্টিকস",
        "description": "Starter motor, fuel pump relay, ignition coil & computer OBD-II error scanning.",
        "description_bn": "স্টার্টার মোটর, ফুয়েল পাম্প, ইগনিশন ও কম্পিউটার OBD স্ক্যানিং।",
        "price": 750,
        "featured": False,
        "tag": "Diagnostics",
        "accent": "#0369a1",
        "icon": "engine",
    },
    {
        "id": "car-tuneup",
        "vehicle": "car",
        "category_label": "Car Service",
        "title": "Periodic Car Tune-Up & Oil Service",
        "title_bn": "সম্পূর্ণ কার টিউন-আপ ও অয়েল সার্ভিস",
        "description": "Engine oil + filter change, spark plug & throttle body clean, suspension & fluid top-up.",
        "description_bn": "ইঞ্জিন অয়েল ও ফিল্টার পরিবর্তন, থ্রটল বডি ক্লিনিং ও সাসপেনশন চেক।",
        "price": 1500,
        "featured": False,
        "tag": "In Workshop",
        "accent": "#232d3b",
        "icon": "wrench",
    },
]


def haversine_km(lat1, lng1, lat2, lng2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def normalize_phone(phone):
    return re.sub(r"\D", "", str(phone or ""))[-10:]


def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_columns(conn, table_name, columns):
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
    for col_name, col_def in columns:
        if col_name not in existing:
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")


def compute_voucher_discount(voucher_row, subtotal):
    if not voucher_row or not voucher_row["is_active"] or subtotal <= 0:
        return 0
    if voucher_row["discount_type"] == "percent":
        disc = round(subtotal * (int(voucher_row["discount_value"]) / 100.0))
        max_d = int(voucher_row["max_discount"] or 0)
        if max_d > 0:
            disc = min(disc, max_d)
        return min(subtotal, max(0, disc))
    return min(subtotal, max(0, int(voucher_row["discount_value"])))


def init_db():
    os.makedirs(UPLOADS_DIR, exist_ok=True)
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                username TEXT NOT NULL UNIQUE,
                password TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'customer',
                shop_id INTEGER,
                membership_plan TEXT NOT NULL DEFAULT 'free',
                membership_since TEXT DEFAULT '',
                created_at TEXT NOT NULL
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
                is_available INTEGER NOT NULL DEFAULT 1,
                payout_account TEXT DEFAULT '',
                username TEXT DEFAULT '',
                password TEXT DEFAULT '',
                lat REAL DEFAULT 23.8103,
                lng REAL DEFAULT 90.4125,
                is_online INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                booking_code TEXT NOT NULL UNIQUE,
                completion_code TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                customer_phone TEXT NOT NULL,
                zone TEXT NOT NULL,
                service_mode TEXT NOT NULL,
                vehicle_type TEXT NOT NULL,
                vehicle_model TEXT DEFAULT '',
                issue_category TEXT NOT NULL,
                issue_notes TEXT DEFAULT '',
                address_text TEXT NOT NULL,
                lat REAL,
                lng REAL,
                scheduled_date TEXT DEFAULT '',
                scheduled_slot TEXT DEFAULT '',
                photo_path TEXT DEFAULT '',
                before_photo_path TEXT DEFAULT '',
                after_photo_path TEXT DEFAULT '',
                visit_fee INTEGER NOT NULL DEFAULT 0,
                service_issue_price INTEGER NOT NULL DEFAULT 0,
                parts_cost INTEGER NOT NULL DEFAULT 0,
                labor_cost INTEGER NOT NULL DEFAULT 0,
                voucher_code TEXT DEFAULT '',
                voucher_discount INTEGER NOT NULL DEFAULT 0,
                membership_discount INTEGER NOT NULL DEFAULT 0,
                platform_commission INTEGER NOT NULL DEFAULT 0,
                quote_note TEXT DEFAULT '',
                quote_status TEXT NOT NULL DEFAULT 'none',
                bill_released INTEGER NOT NULL DEFAULT 0,
                bill_condition_accepted INTEGER NOT NULL DEFAULT 0,
                escalated_to_shop INTEGER NOT NULL DEFAULT 0,
                payment_method TEXT NOT NULL DEFAULT 'bKash',
                payment_status TEXT NOT NULL DEFAULT 'on_hold',
                shop_payout_status TEXT NOT NULL DEFAULT 'pending',
                assigned_shop_id INTEGER,
                assigned_mechanic_name TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (assigned_shop_id) REFERENCES partner_shops(id)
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
                description TEXT DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );
            """
        )

        ensure_columns(
            conn,
            "partner_shops",
            [
                ("username", "TEXT DEFAULT ''"),
                ("password", "TEXT DEFAULT ''"),
                ("lat", "REAL DEFAULT 23.8103"),
                ("lng", "REAL DEFAULT 90.4125"),
                ("is_online", "INTEGER NOT NULL DEFAULT 0"),
            ],
        )
        ensure_columns(
            conn,
            "bookings",
            [
                ("user_id", "INTEGER"),
                ("before_photo_path", "TEXT DEFAULT ''"),
                ("after_photo_path", "TEXT DEFAULT ''"),
                ("service_issue_price", "INTEGER NOT NULL DEFAULT 0"),
                ("voucher_code", "TEXT DEFAULT ''"),
                ("voucher_discount", "INTEGER NOT NULL DEFAULT 0"),
                ("membership_discount", "INTEGER NOT NULL DEFAULT 0"),
                ("bill_released", "INTEGER NOT NULL DEFAULT 0"),
                ("bill_condition_accepted", "INTEGER NOT NULL DEFAULT 0"),
            ],
        )

        # Seed partner workshops
        count = conn.execute("SELECT COUNT(*) FROM partner_shops").fetchone()[0]
        if count == 0:
            now = datetime.now().isoformat(timespec="seconds")
            shops = [
                ("Bismillah Auto Care & Parts", "Md. Rafiqul Islam", "01711-000101", "bashundhara", "Bashundhara Gate / Kuril Bishwa Road, Block A Edge", 1, 0, 1, "DBBL Bank / bKash Merchant", "shop1", "mech123", 23.8223, 90.4257, 1, now),
                ("300 Feet Bike & Quick Fix", "Sohel Rana", "01819-000102", "bashundhara", "Near Apollo / Evercare Link Road, Bashundhara R/A", 1, 1, 1, "bKash / Bank NPSB", "shop2", "mech123", 23.8145, 90.4310, 1, now),
                ("Dhanmondi Metro Motors", "Kamrul Hasan", "01712-000201", "dhanmondi", "Satmasjid Road (Near Road 9/A), Dhanmondi", 1, 0, 1, "City Bank / Nagad", "shop3", "mech123", 23.7461, 90.3742, 0, now),
                ("Jigatola Two-Wheeler Workshop", "Tariqul Alam", "01911-000202", "dhanmondi", "Jigatola Bus Stand / Road 5, Dhanmondi", 0, 1, 1, "bKash / Bank Transfer", "shop4", "mech123", 23.7385, 90.3735, 0, now),
            ]
            conn.executemany(
                """
                INSERT INTO partner_shops
                (shop_name, owner_name, phone, zone, address, supports_car, supports_bike, is_available,
                 payout_account, username, password, lat, lng, is_online, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                shops,
            )
        else:
            existing_shops = conn.execute("SELECT id, zone, username FROM partner_shops ORDER BY id ASC").fetchall()
            for idx, sh in enumerate(existing_shops, start=1):
                if not sh["username"]:
                    z_lat, z_lng = ZONE_COORDS.get(sh["zone"], (23.8103, 90.4125))
                    conn.execute(
                        "UPDATE partner_shops SET username = ?, password = ?, lat = ?, lng = ? WHERE id = ?",
                        (f"shop{idx}", "mech123", z_lat, z_lng, sh["id"]),
                    )

        # Seed users (customer demo + workshop accounts synced into users table)
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            now = datetime.now().isoformat(timespec="seconds")
            conn.execute(
                """
                INSERT INTO users (name, phone, username, password, role, shop_id, membership_plan, membership_since, created_at)
                VALUES (?, ?, ?, ?, 'customer', NULL, 'silver', ?, ?)
                """,
                ("Tanvir Ahmed", "01715-550112", "customer1", "mech123", now, now),
            )
            for sh in conn.execute("SELECT * FROM partner_shops").fetchall():
                if sh["username"]:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO users (name, phone, username, password, role, shop_id, membership_plan, created_at)
                        VALUES (?, ?, ?, ?, 'workshop', ?, 'free', ?)
                        """,
                        (sh["owner_name"], sh["phone"], sh["username"], sh["password"] or "mech123", sh["id"], now),
                    )

        # Seed vouchers
        if conn.execute("SELECT COUNT(*) FROM vouchers").fetchone()[0] == 0:
            now = datetime.now().isoformat(timespec="seconds")
            conn.executemany(
                "INSERT INTO vouchers (code, discount_type, discount_value, max_discount, description, is_active, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
                [
                    ("MECH50", "flat", 50, 50, "৳50 instant off any Mech service", now),
                    ("MECH10", "percent", 10, 300, "10% off total bill (up to ৳300)", now),
                    ("FIRST100", "flat", 100, 100, "৳100 discount for Mech members", now),
                ],
            )

        # Seed promo ads
        if conn.execute("SELECT COUNT(*) FROM ads").fetchone()[0] == 0:
            now = datetime.now().isoformat(timespec="seconds")
            conn.executemany(
                "INSERT INTO ads (badge, title, subtitle, cta_text, target_filter, bg_style, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    ("FLASH OFFER • BASHUNDHARA & DHANMONDI", "Welcome to Mech — Roadside, Home & In-Workshop Care", "Verified Car & Bike mechanics within 25 km. Hold-bill safety, vouchers & Mech Membership.", "Book a Service", "all", "slate", 1, now),
                    ("BIKE CARE SPECIAL", "Flat Tire, Clutch Cable & Master Bike Tune-Up from ৳200", "Use code MECH50 for ৳50 off, or join Mech Silver for 10% off every service.", "Explore Bike Services", "bike", "orange", 1, now),
                    ("CAR EMERGENCY & AC", "Car Dead Battery Jumpstart & AC Cooling Checkup", "Stuck on 300 Feet or Satmasjid Road? Specialists arrive fast with jumper cables & OBD scan.", "Explore Car Services", "car", "blue", 1, now),
                ],
            )

        # Seed sample bookings
        if conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 0:
            now = datetime.now().isoformat(timespec="seconds")
            cust_row = conn.execute("SELECT id FROM users WHERE username = 'customer1'").fetchone()
            cust_id = cust_row["id"] if cust_row else None
            sample_bookings = [
                (cust_id, "MECH-1001", "4829", "Tanvir Ahmed", "01715-550112", "bashundhara", "roadside", "car", "Toyota Premio 2016", "Car Dead Battery / Jumpstart", "Car won't start near 300 Feet entrance.", "300 Feet Expressway, near Bashundhara Gate", 23.8223, 90.4257, "", "Immediate SOS", "", "", "", 600, 500, 0, 500, "", 0, 0, 150, "Jumpstart + alternator check completed.", "approved", 1, 1, 0, "bKash", "paid_to_platform", "pending", 2, "Rashed", "completed", now, now),
                (None, "MECH-1002", "7315", "Nusrat Jahan", "01817-882244", "dhanmondi", "home", "bike", "Yamaha FZ-S V3", "Flat Tire / Puncture Repair", "Rear tire flat in basement parking.", "House 24, Road 10/A, Dhanmondi", 23.7461, 90.3742, datetime.now().strftime("%Y-%m-%d"), "04:00 PM - 06:00 PM", "", "", "", 250, 250, 0, 250, "", 0, 0, 0, "", "none", 0, 1, 0, "bKash", "on_hold", "pending", None, "", "pending", now, now),
            ]
            conn.executemany(
                """
                INSERT INTO bookings (
                    user_id, booking_code, completion_code, customer_name, customer_phone, zone,
                    service_mode, vehicle_type, vehicle_model, issue_category, issue_notes,
                    address_text, lat, lng, scheduled_date, scheduled_slot, photo_path,
                    before_photo_path, after_photo_path,
                    visit_fee, service_issue_price, parts_cost, labor_cost,
                    voucher_code, voucher_discount, membership_discount,
                    platform_commission, quote_note, quote_status, bill_released,
                    bill_condition_accepted, escalated_to_shop, payment_method, payment_status,
                    shop_payout_status, assigned_shop_id, assigned_mechanic_name, status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                sample_bookings,
            )


def generate_booking_code(conn):
    row = conn.execute("SELECT MAX(id) AS max_id FROM bookings").fetchone()
    next_num = 1001 + (row["max_id"] or 0)
    return f"MECH-{next_num}"


def save_photo_data_url(data_url, booking_code, tag="cust"):
    if not data_url or not isinstance(data_url, str):
        return ""
    match = re.match(r"^data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=]+)$", data_url.strip())
    if not match:
        return ""
    ext = "jpg" if match.group(1) == "jpeg" else match.group(1)
    raw = base64.b64decode(match.group(2))
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("Photo exceeds 4 MB limit.")
    safe_name = f"{booking_code}_{tag}_{random.randint(100, 999)}.{ext}"
    full_path = os.path.join(UPLOADS_DIR, safe_name)
    with open(full_path, "wb") as f:
        f.write(raw)
    return f"/uploads/{safe_name}"


def serialize_booking(row, shop_row=None, distance_km=None):
    data = dict(row)
    visit_fee = int(data.get("visit_fee") or 0)
    parts_cost = int(data.get("parts_cost") or 0)
    labor_cost = int(data.get("labor_cost") or 0)
    v_disc = int(data.get("voucher_discount") or 0)
    m_disc = int(data.get("membership_discount") or 0)
    subtotal = visit_fee + parts_cost + labor_cost
    total_bill = max(0, subtotal - v_disc - m_disc)
    data["subtotal"] = subtotal
    data["total_bill"] = total_bill
    data["shop_net_payout"] = max(0, total_bill - int(data.get("platform_commission") or 0))
    if not data.get("before_photo_path") and data.get("photo_path"):
        data["before_photo_path"] = data["photo_path"]
    if data.get("lat") is not None and data.get("lng") is not None:
        data["maps_url"] = f"https://www.google.com/maps?q={data['lat']},{data['lng']}"
    else:
        data["maps_url"] = ""
    if shop_row:
        safe_shop = dict(shop_row)
        safe_shop.pop("password", None)
        data["assigned_shop"] = safe_shop
    else:
        data["assigned_shop"] = None
    if distance_km is not None:
        data["distance_km"] = round(distance_km, 2)
    return data


def sanitize_shop(row, include_secret=False):
    d = dict(row)
    if not include_secret:
        d.pop("password", None)
    return d


def sanitize_user(row):
    d = dict(row)
    d.pop("password", None)
    return d


def fetch_booking_full(conn, where_clause, params):
    row = conn.execute(f"SELECT * FROM bookings WHERE {where_clause}", params).fetchone()
    if not row:
        return None
    shop = None
    if row["assigned_shop_id"]:
        shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (row["assigned_shop_id"],)).fetchone()
    return serialize_booking(row, shop)


def find_active_unpaid_booking(conn, user_id=None, phone=""):
    """Return active booking if user/phone has an unresolved or unpaid order."""
    rows = conn.execute(
        "SELECT * FROM bookings WHERE status NOT IN ('completed', 'cancelled') OR payment_status != 'paid_to_platform' ORDER BY id DESC"
    ).fetchall()
    norm = normalize_phone(phone)
    for r in rows:
        if user_id and r["user_id"] == user_id:
            return serialize_booking(r)
        if norm and normalize_phone(r["customer_phone"]) == norm:
            return serialize_booking(r)
    return None


class AppHandler(SimpleHTTPRequestHandler):

    def _get_session(self):
        cookie_header = self.headers.get("Cookie", "")
        for part in cookie_header.split(";"):
            part = part.strip()
            if part.startswith("gc_session="):
                token = part[len("gc_session="):]
                session = SESSIONS.get(token)
                if session:
                    return session
        return None

    def _get_session_role(self):
        s = self._get_session()
        return s.get("role") if s else None

    def _create_session(self, role, user_id=None, shop_id=None, username=""):
        token = secrets.token_hex(32)
        SESSIONS[token] = {
            "role": role,
            "user_id": user_id,
            "shop_id": shop_id,
            "username": username,
            "created": datetime.now().isoformat(),
        }
        return token

    def _clear_session(self):
        cookie_header = self.headers.get("Cookie", "")
        for part in cookie_header.split(";"):
            part = part.strip()
            if part.startswith("gc_session="):
                token = part[len("gc_session="):]
                SESSIONS.pop(token, None)

    def _require_admin(self):
        if self._get_session_role() == "admin":
            return True
        accept = self.headers.get("Accept", "")
        if "text/html" in accept:
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/login")
            self.end_headers()
        else:
            self.send_json({"error": "Admin authentication required."}, HTTPStatus.UNAUTHORIZED)
        return False

    def _require_workshop(self):
        s = self._get_session()
        if s and s.get("role") == "workshop" and s.get("shop_id"):
            return s["shop_id"]
        accept = self.headers.get("Accept", "")
        if "text/html" in accept:
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/login")
            self.end_headers()
        else:
            self.send_json({"error": "Workshop login required."}, HTTPStatus.UNAUTHORIZED)
        return None

    def _require_customer(self):
        s = self._get_session()
        if s and s.get("user_id"):
            return s["user_id"]
        self.send_json({"error": "Please log in first."}, HTTPStatus.UNAUTHORIZED)
        return None

    def translate_path(self, path):
        clean_path = urllib.parse.urlparse(path).path
        if clean_path.startswith("/uploads/"):
            rel = os.path.basename(clean_path[len("/uploads/"):])
            return os.path.join(UPLOADS_DIR, rel)
        if clean_path in ("/admin", "/admin.html"):
            return os.path.join(PUBLIC_DIR, "admin.html")
        if clean_path in ("/workshop", "/workshop.html"):
            return os.path.join(PUBLIC_DIR, "workshop.html")
        if clean_path in ("/login", "/login.html"):
            return os.path.join(PUBLIC_DIR, "login.html")
        if clean_path in ("/", ""):
            return os.path.join(PUBLIC_DIR, "index.html")
        rel = clean_path.lstrip("/").replace("/", os.sep)
        return os.path.join(PUBLIC_DIR, rel)

    def send_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json_with_cookie(self, payload, token, status=HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Set-Cookie", f"gc_session={token}; HttpOnly; Path=/; SameSite=Strict")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0 or length > 10 * 1024 * 1024:
            return None
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    # ── GET ──────────────────────────────────────────────────────────────────

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("/admin", "/admin.html", "/api/bookings", "/api/shops", "/api/admin/users", "/api/admin/vouchers"):
            if not self._require_admin():
                return

        if path in ("/workshop", "/workshop.html", "/api/workshop/me", "/api/workshop/requests"):
            shop_id = self._require_workshop()
            if not shop_id:
                return
        else:
            shop_id = None

        if path == "/api/health":
            return self.send_json({"ok": True, "brand": "Mech", "hours": "8:00 AM - 11:00 PM", "zones": ["bashundhara", "dhanmondi"]})

        if path == "/api/me":
            s = self._get_session()
            if not s:
                return self.send_json({"authenticated": False, "role": None})
            with get_conn() as conn:
                user_data = None
                history = []
                active_booking = None
                if s.get("user_id"):
                    u = conn.execute("SELECT * FROM users WHERE id = ?", (s["user_id"],)).fetchone()
                    if u:
                        user_data = sanitize_user(u)
                        norm = normalize_phone(u["phone"])
                        all_rows = conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall()
                        shops_map = {sh["id"]: sh for sh in conn.execute("SELECT * FROM partner_shops").fetchall()}
                        for r in all_rows:
                            if r["user_id"] == u["id"] or (norm and normalize_phone(r["customer_phone"]) == norm):
                                sb = serialize_booking(r, shops_map.get(r["assigned_shop_id"]))
                                history.append(sb)
                                if not active_booking and (sb["status"] not in ("completed", "cancelled") or sb["payment_status"] != "paid_to_platform"):
                                    active_booking = sb
                return self.send_json({
                    "authenticated": True,
                    "role": s.get("role"),
                    "username": s.get("username"),
                    "shop_id": s.get("shop_id"),
                    "user": user_data,
                    "services_taken": len(history),
                    "completed_count": sum(1 for h in history if h["status"] == "completed"),
                    "active_booking": active_booking,
                    "history": history,
                    "membership_plans": MEMBERSHIP_PLANS,
                })

        if path == "/api/catalog":
            return self.send_json({
                "services": SERVICE_CATALOG,
                "visit_fees": VISIT_FEES,
                "membership_plans": MEMBERSHIP_PLANS,
            })

        if path == "/api/ads":
            include_all = qs.get("all", [""])[0] == "1" and self._get_session_role() == "admin"
            with get_conn() as conn:
                if include_all:
                    rows = conn.execute("SELECT * FROM ads ORDER BY id DESC").fetchall()
                else:
                    rows = conn.execute("SELECT * FROM ads WHERE is_active = 1 ORDER BY id ASC").fetchall()
                return self.send_json({"ads": [dict(r) for r in rows]})

        if path == "/api/admin/users":
            with get_conn() as conn:
                rows = conn.execute("SELECT * FROM users ORDER BY id DESC").fetchall()
                return self.send_json({"users": [sanitize_user(r) for r in rows]})

        if path == "/api/admin/vouchers":
            with get_conn() as conn:
                rows = conn.execute("SELECT * FROM vouchers ORDER BY id DESC").fetchall()
                return self.send_json({"vouchers": [dict(r) for r in rows]})

        if path == "/api/shops":
            zone = (qs.get("zone", [""])[0]).strip().lower()
            with get_conn() as conn:
                if zone in VALID_ZONES:
                    rows = conn.execute("SELECT * FROM partner_shops WHERE zone = ? ORDER BY id ASC", (zone,)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM partner_shops ORDER BY zone ASC, id ASC").fetchall()
                return self.send_json({"shops": [sanitize_shop(r, include_secret=True) for r in rows]})

        if path == "/api/bookings":
            zone = (qs.get("zone", [""])[0]).strip().lower()
            with get_conn() as conn:
                if zone in VALID_ZONES:
                    rows = conn.execute("SELECT * FROM bookings WHERE zone = ? ORDER BY id DESC", (zone,)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall()
                shops_map = {s["id"]: s for s in conn.execute("SELECT * FROM partner_shops").fetchall()}
                result = [serialize_booking(r, shops_map.get(r["assigned_shop_id"])) for r in rows]
                return self.send_json({"bookings": result})

        if path == "/api/bookings/track":
            code = (qs.get("code", [""])[0]).strip().upper()
            phone = (qs.get("phone", [""])[0]).strip()
            with get_conn() as conn:
                if code:
                    item = fetch_booking_full(conn, "UPPER(booking_code) = ?", (code,))
                    if not item:
                        return self.send_json({"error": "Booking ID not found."}, HTTPStatus.NOT_FOUND)
                    return self.send_json({"booking": item})
                if phone:
                    digits = re.sub(r"\D", "", phone)[-8:]
                    rows = conn.execute("SELECT * FROM bookings ORDER BY id DESC").fetchall()
                    for r in rows:
                        if digits and digits in re.sub(r"\D", "", r["customer_phone"]):
                            shop = None
                            if r["assigned_shop_id"]:
                                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (r["assigned_shop_id"],)).fetchone()
                            return self.send_json({"booking": serialize_booking(r, shop)})
                    return self.send_json({"error": "No booking found for that phone number."}, HTTPStatus.NOT_FOUND)
                return self.send_json({"error": "Provide a booking code or phone number."}, HTTPStatus.BAD_REQUEST)

        if path == "/api/workshop/me":
            with get_conn() as conn:
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id,)).fetchone()
                if not shop:
                    return self.send_json({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
                return self.send_json({"shop": sanitize_shop(shop)})

        if path == "/api/workshop/requests":
            with get_conn() as conn:
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id,)).fetchone()
                if not shop:
                    return self.send_json({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)

                s_lat = shop["lat"] if shop["lat"] is not None else ZONE_COORDS.get(shop["zone"], (23.8103, 90.4125))[0]
                s_lng = shop["lng"] if shop["lng"] is not None else ZONE_COORDS.get(shop["zone"], (23.8103, 90.4125))[1]

                nearby = []
                if shop["is_online"]:
                    open_rows = conn.execute(
                        "SELECT * FROM bookings WHERE assigned_shop_id IS NULL AND status IN ('pending', 'confirmed') ORDER BY id DESC"
                    ).fetchall()
                    for r in open_rows:
                        if r["vehicle_type"] == "car" and not shop["supports_car"]:
                            continue
                        if r["vehicle_type"] == "bike" and not shop["supports_bike"]:
                            continue
                        b_lat = r["lat"] if r["lat"] is not None else ZONE_COORDS.get(r["zone"], (23.8103, 90.4125))[0]
                        b_lng = r["lng"] if r["lng"] is not None else ZONE_COORDS.get(r["zone"], (23.8103, 90.4125))[1]
                        dist = haversine_km(float(s_lat), float(s_lng), float(b_lat), float(b_lng))
                        if dist <= 25.0:
                            nearby.append(serialize_booking(r, None, distance_km=dist))

                active_rows = conn.execute(
                    "SELECT * FROM bookings WHERE assigned_shop_id = ? ORDER BY id DESC", (shop_id,)
                ).fetchall()
                active_jobs = []
                for r in active_rows:
                    b_lat = r["lat"] if r["lat"] is not None else ZONE_COORDS.get(r["zone"], (23.8103, 90.4125))[0]
                    b_lng = r["lng"] if r["lng"] is not None else ZONE_COORDS.get(r["zone"], (23.8103, 90.4125))[1]
                    dist = haversine_km(float(s_lat), float(s_lng), float(b_lat), float(b_lng))
                    active_jobs.append(serialize_booking(r, shop, distance_km=dist))

                return self.send_json({
                    "shop": sanitize_shop(shop),
                    "radius_km": 25,
                    "nearby_requests": nearby,
                    "active_jobs": active_jobs,
                })

        return super().do_GET()

    # ── POST ─────────────────────────────────────────────────────────────────

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/logout":
            self._clear_session()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Set-Cookie", "gc_session=; HttpOnly; Path=/; SameSite=Strict; Max-Age=0")
            body = json.dumps({"redirect": "/login"}).encode("utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        try:
            data = self.read_json_body()
        except Exception:
            return self.send_json({"error": "Invalid JSON body."}, HTTPStatus.BAD_REQUEST)

        if data is None:
            return self.send_json({"error": "Request body required."}, HTTPStatus.BAD_REQUEST)

        # ── Registration (Always defaults to role = 'customer') ──────────────
        if path == "/api/register":
            name = str(data.get("name", "")).strip()
            phone = str(data.get("phone", "")).strip()
            username = str(data.get("username", "")).strip().lower()
            password = str(data.get("password", "")).strip()
            if not name or not phone or not username or len(password) < 4:
                return self.send_json(
                    {"error": "Name, phone, username, and password (min 4 chars) are required."},
                    HTTPStatus.BAD_REQUEST,
                )
            if username == ADMIN_USER.lower():
                return self.send_json({"error": "Username already reserved."}, HTTPStatus.CONFLICT)

            now = datetime.now().isoformat(timespec="seconds")
            with get_conn() as conn:
                if conn.execute("SELECT id FROM users WHERE LOWER(username) = ?", (username,)).fetchone():
                    return self.send_json({"error": "Username already exists. Please choose another."}, HTTPStatus.CONFLICT)
                cur = conn.execute(
                    """
                    INSERT INTO users (name, phone, username, password, role, shop_id, membership_plan, membership_since, created_at)
                    VALUES (?, ?, ?, ?, 'customer', NULL, 'free', ?, ?)
                    """,
                    (name, phone, username, password, now, now),
                )
                uid = cur.lastrowid
                user = sanitize_user(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())
                token = self._create_session("customer", user_id=uid, username=username)
                return self.send_json_with_cookie({"user": user, "role": "customer", "redirect": "/"}, token, HTTPStatus.CREATED)

        # ── Unified Login (Admin, Workshop, Customer) ────────────────────────
        if path == "/api/login":
            username = str(data.get("username", "")).strip()
            password = str(data.get("password", "")).strip()

            # 1. Env-var super admin
            if ADMIN_PASS and username == ADMIN_USER and password == ADMIN_PASS:
                token = self._create_session("admin", username=username)
                return self.send_json_with_cookie({"role": "admin", "redirect": "/admin"}, token)

            # 2. Users table (customer, workshop, or admin promoted by admin)
            if username and password:
                with get_conn() as conn:
                    u = conn.execute(
                        "SELECT * FROM users WHERE LOWER(username) = ? AND password = ?",
                        (username.lower(), password),
                    ).fetchone()
                    if u:
                        role = u["role"]
                        redirect = "/admin" if role == "admin" else ("/workshop" if role == "workshop" else "/")
                        token = self._create_session(role, user_id=u["id"], shop_id=u["shop_id"], username=u["username"])
                        return self.send_json_with_cookie(
                            {"role": role, "user": sanitize_user(u), "redirect": redirect},
                            token,
                        )

                    # 3. Direct partner_shops fallback
                    shop = conn.execute(
                        "SELECT * FROM partner_shops WHERE LOWER(username) = ? AND password = ?",
                        (username.lower(), password),
                    ).fetchone()
                    if shop:
                        token = self._create_session("workshop", shop_id=shop["id"], username=shop["username"])
                        return self.send_json_with_cookie(
                            {"role": "workshop", "shop_name": shop["shop_name"], "redirect": "/workshop"},
                            token,
                        )

            return self.send_json({"error": "Invalid username or password."}, HTTPStatus.UNAUTHORIZED)

        # ── Customer Upgrade Membership Plan ─────────────────────────────────
        if path == "/api/customer/membership":
            uid = self._require_customer()
            if not uid:
                return
            plan = str(data.get("plan", "")).strip().lower()
            if plan not in MEMBERSHIP_PLANS:
                return self.send_json({"error": "Invalid membership plan."}, HTTPStatus.BAD_REQUEST)
            now = datetime.now().isoformat(timespec="seconds")
            with get_conn() as conn:
                conn.execute("UPDATE users SET membership_plan = ?, membership_since = ? WHERE id = ?", (plan, now, uid))
                user = sanitize_user(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())
                return self.send_json({"user": user, "plan": MEMBERSHIP_PLANS[plan]})

        # ── Validate Voucher Code ────────────────────────────────────────────
        if path == "/api/vouchers/validate":
            code = str(data.get("code", "")).strip().upper()
            subtotal = max(0, int(data.get("subtotal") or 0))
            with get_conn() as conn:
                v = conn.execute("SELECT * FROM vouchers WHERE UPPER(code) = ? AND is_active = 1", (code,)).fetchone()
                if not v:
                    return self.send_json({"error": "Invalid or expired voucher code."}, HTTPStatus.NOT_FOUND)
                disc = compute_voucher_discount(v, subtotal)
                return self.send_json({"voucher": dict(v), "discount": disc})

        # ── Create Booking (Enforce 1 Active Booking Rule + Mandatory Radio) ──
        if path == "/api/bookings":
            sess = self._get_session()
            uid = sess.get("user_id") if sess else None

            customer_name = str(data.get("customer_name", "")).strip()
            customer_phone = str(data.get("customer_phone", "")).strip()
            zone = str(data.get("zone", "")).strip().lower()
            service_mode = str(data.get("service_mode", "")).strip().lower()
            vehicle_type = str(data.get("vehicle_type", "")).strip().lower()
            vehicle_model = str(data.get("vehicle_model", "")).strip()
            issue_category = str(data.get("issue_category", "")).strip()
            issue_notes = str(data.get("issue_notes", "")).strip()
            address_text = str(data.get("address_text", "")).strip()
            scheduled_date = str(data.get("scheduled_date", "")).strip()
            scheduled_slot = str(data.get("scheduled_slot", "")).strip()
            payment_method = str(data.get("payment_method", "bKash")).strip()
            voucher_code = str(data.get("voucher_code", "")).strip().upper()
            bill_condition_accepted = bool(data.get("bill_condition_accepted", False))
            service_issue_price = max(0, int(data.get("service_issue_price") or 0))
            lat = data.get("lat")
            lng = data.get("lng")

            if not customer_name or not customer_phone or not address_text or not issue_category:
                return self.send_json({"error": "Please fill in your name, phone number, issue, and location."}, HTTPStatus.BAD_REQUEST)
            if not bill_condition_accepted:
                return self.send_json({"error": "Please confirm that the final bill may change based on vehicle condition."}, HTTPStatus.BAD_REQUEST)
            if zone not in VALID_ZONES or service_mode not in VALID_MODES or vehicle_type not in VALID_VEHICLES:
                return self.send_json({"error": "Invalid zone, service mode, or vehicle type."}, HTTPStatus.BAD_REQUEST)

            with get_conn() as conn:
                # Bug fix: Block multiple active/unpaid bookings until resolved & paid
                active_existing = find_active_unpaid_booking(conn, user_id=uid, phone=customer_phone)
                if active_existing:
                    return self.send_json(
                        {
                            "error": f"You already have an active booking ({active_existing['booking_code']}). You can book again only after your current issue is completed and the bill is paid.",
                            "active_booking_code": active_existing["booking_code"],
                        },
                        HTTPStatus.CONFLICT,
                    )

                visit_fee = VISIT_FEES[service_mode][vehicle_type]
                membership_discount = 0
                if uid:
                    u = conn.execute("SELECT membership_plan FROM users WHERE id = ?", (uid,)).fetchone()
                    if u and u["membership_plan"] in MEMBERSHIP_PLANS:
                        plan_cfg = MEMBERSHIP_PLANS[u["membership_plan"]]
                        if plan_cfg["free_visits"] > 0 and visit_fee > 0:
                            visit_fee = 0
                        if plan_cfg["discount_pct"] > 0:
                            membership_discount = round(service_issue_price * (plan_cfg["discount_pct"] / 100.0))

                subtotal = visit_fee + service_issue_price
                voucher_discount = 0
                applied_voucher = ""
                if voucher_code:
                    v = conn.execute("SELECT * FROM vouchers WHERE UPPER(code) = ? AND is_active = 1", (voucher_code,)).fetchone()
                    if not v:
                        return self.send_json({"error": "Invalid voucher code."}, HTTPStatus.BAD_REQUEST)
                    voucher_discount = compute_voucher_discount(v, max(0, subtotal - membership_discount))
                    applied_voucher = v["code"]

                now = datetime.now().isoformat(timespec="seconds")
                completion_code = f"{random.randint(1000, 9999)}"
                default_slot = (
                    "Immediate SOS"
                    if service_mode == "roadside"
                    else ("Workshop Bay Drop-in" if service_mode == "in_workshop" else "04:00 PM - 06:00 PM")
                )

                booking_code = generate_booking_code(conn)
                try:
                    photo_path = save_photo_data_url(data.get("photo_data", ""), booking_code, tag="before")
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

                conn.execute(
                    """
                    INSERT INTO bookings (
                        user_id, booking_code, completion_code, customer_name, customer_phone, zone,
                        service_mode, vehicle_type, vehicle_model, issue_category, issue_notes,
                        address_text, lat, lng, scheduled_date, scheduled_slot, photo_path,
                        before_photo_path, after_photo_path,
                        visit_fee, service_issue_price, labor_cost, voucher_code, voucher_discount,
                        membership_discount, bill_released, bill_condition_accepted,
                        escalated_to_shop, payment_method, payment_status, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, 0, 1, ?, ?, 'on_hold', 'pending', ?, ?)
                    """,
                    (
                        uid,
                        booking_code,
                        completion_code,
                        customer_name,
                        customer_phone,
                        zone,
                        service_mode,
                        vehicle_type,
                        vehicle_model,
                        issue_category,
                        issue_notes,
                        address_text,
                        float(lat) if lat not in (None, "") else None,
                        float(lng) if lng not in (None, "") else None,
                        scheduled_date,
                        scheduled_slot or default_slot,
                        photo_path,
                        photo_path,
                        visit_fee,
                        service_issue_price,
                        service_issue_price,
                        applied_voucher,
                        voucher_discount,
                        membership_discount,
                        1 if service_mode == "in_workshop" else 0,
                        payment_method if payment_method in ("bKash", "Nagad", "Cash") else "bKash",
                        now,
                        now,
                    ),
                )
                booking = fetch_booking_full(conn, "booking_code = ?", (booking_code,))
                return self.send_json({"booking": booking}, HTTPStatus.CREATED)

        # ── Apply Voucher to Existing Booking (While Unpaid) ─────────────────
        match_voucher = re.match(r"^/api/bookings/([^/]+)/apply-voucher$", path)
        if match_voucher:
            code = urllib.parse.unquote(match_voucher.group(1)).upper()
            v_code = str(data.get("voucher_code", "")).strip().upper()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if b["payment_status"] == "paid_to_platform":
                    return self.send_json({"error": "Order already paid."}, HTTPStatus.BAD_REQUEST)
                v = conn.execute("SELECT * FROM vouchers WHERE UPPER(code) = ? AND is_active = 1", (v_code,)).fetchone()
                if not v:
                    return self.send_json({"error": "Invalid or inactive voucher code."}, HTTPStatus.NOT_FOUND)
                subtotal = int(b["visit_fee"]) + int(b["parts_cost"]) + int(b["labor_cost"])
                after_mem = max(0, subtotal - int(b["membership_discount"] or 0))
                disc = compute_voucher_discount(v, after_mem)
                conn.execute(
                    "UPDATE bookings SET voucher_code = ?, voucher_discount = ?, updated_at = ? WHERE id = ?",
                    (v["code"], disc, datetime.now().isoformat(timespec="seconds"), b["id"]),
                )
                return self.send_json({"booking": fetch_booking_full(conn, "id = ?", (b["id"],))})

        # ── Customer Pay Final Bill (Only After Workshop Releases Bill) ──────
        match_pay = re.match(r"^/api/bookings/([^/]+)/pay$", path)
        if match_pay:
            code = urllib.parse.unquote(match_pay.group(1)).upper()
            method = str(data.get("payment_method", "bKash")).strip()
            with get_conn() as conn:
                b = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not b:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if not b["bill_released"]:
                    return self.send_json(
                        {"error": "Bill is still on hold while mechanic completes the service. Wait for workshop bill confirmation."},
                        HTTPStatus.BAD_REQUEST,
                    )
                now = datetime.now().isoformat(timespec="seconds")
                conn.execute(
                    """
                    UPDATE bookings
                    SET payment_method = ?, payment_status = 'paid_to_platform', quote_status = 'approved',
                        status = 'completed', updated_at = ?
                    WHERE id = ?
                    """,
                    (method if method in ("bKash", "Nagad", "Cash") else b["payment_method"], now, b["id"]),
                )
                return self.send_json({"booking": fetch_booking_full(conn, "id = ?", (b["id"],))})

        # ── Customer Approve / Decline Quote ─────────────────────────────────
        match_approve = re.match(r"^/api/bookings/([^/]+)/approve-quote$", path)
        if match_approve:
            code = urllib.parse.unquote(match_approve.group(1)).upper()
            approved = bool(data.get("approved", True))
            with get_conn() as conn:
                existing = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not existing:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                new_q_status = "approved" if approved else "rejected"
                new_status = "quote_approved" if approved else existing["status"]
                conn.execute(
                    "UPDATE bookings SET quote_status = ?, status = ?, updated_at = ? WHERE id = ?",
                    (new_q_status, new_status, datetime.now().isoformat(timespec="seconds"), existing["id"]),
                )
                return self.send_json({"booking": fetch_booking_full(conn, "id = ?", (existing["id"],))})

        # ── Workshop Accept Request ──────────────────────────────────────────
        match_ws_accept = re.match(r"^/api/workshop/bookings/([^/]+)/accept$", path)
        if match_ws_accept:
            shop_id = self._require_workshop()
            if not shop_id:
                return
            code = urllib.parse.unquote(match_ws_accept.group(1)).upper()
            mechanic_name = str(data.get("mechanic_name", "")).strip()
            with get_conn() as conn:
                existing = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not existing:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if existing["assigned_shop_id"] and existing["assigned_shop_id"] != shop_id:
                    return self.send_json({"error": "Another workshop already accepted this request."}, HTTPStatus.CONFLICT)
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id,)).fetchone()
                now = datetime.now().isoformat(timespec="seconds")
                conn.execute(
                    """
                    UPDATE bookings
                    SET assigned_shop_id = ?, assigned_mechanic_name = ?, status = 'dispatched',
                        payment_status = 'on_hold', bill_released = 0, updated_at = ?
                    WHERE id = ?
                    """,
                    (shop_id, mechanic_name or shop["owner_name"], now, existing["id"]),
                )
                return self.send_json({"booking": fetch_booking_full(conn, "id = ?", (existing["id"],))})

        # ── Admin Create Partner Workshop ────────────────────────────────────
        if path == "/api/shops":
            if not self._require_admin():
                return
            shop_name = str(data.get("shop_name", "")).strip()
            owner_name = str(data.get("owner_name", "")).strip()
            phone = str(data.get("phone", "")).strip()
            zone = str(data.get("zone", "")).strip().lower()
            address = str(data.get("address", "")).strip()
            username = str(data.get("username", "")).strip().lower()
            password = str(data.get("password", "")).strip()
            z_lat, z_lng = ZONE_COORDS.get(zone, (23.8103, 90.4125))
            lat = float(data["lat"]) if data.get("lat") not in (None, "") else z_lat
            lng = float(data["lng"]) if data.get("lng") not in (None, "") else z_lng

            if not shop_name or not owner_name or not phone or zone not in VALID_ZONES or not address:
                return self.send_json({"error": "All partner shop fields are required."}, HTTPStatus.BAD_REQUEST)

            now = datetime.now().isoformat(timespec="seconds")
            with get_conn() as conn:
                if not username:
                    next_num = (conn.execute("SELECT MAX(id) FROM partner_shops").fetchone()[0] or 0) + 1
                    username = f"shop{next_num}"
                if not password:
                    password = "mech123"
                cur = conn.execute(
                    """
                    INSERT INTO partner_shops
                    (shop_name, owner_name, phone, zone, address, supports_car, supports_bike, is_available,
                     payout_account, username, password, lat, lng, is_online, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        shop_name, owner_name, phone, zone, address,
                        1 if data.get("supports_car", True) else 0,
                        1 if data.get("supports_bike", True) else 0,
                        str(data.get("payout_account", "bKash / Bank")).strip(),
                        username, password, lat, lng, now,
                    ),
                )
                shop_id_new = cur.lastrowid
                conn.execute(
                    """
                    INSERT OR IGNORE INTO users (name, phone, username, password, role, shop_id, membership_plan, created_at)
                    VALUES (?, ?, ?, ?, 'workshop', ?, 'free', ?)
                    """,
                    (owner_name, phone, username, password, shop_id_new, now),
                )
                shop = sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id_new,)).fetchone(), include_secret=True)
                return self.send_json({"shop": shop}, HTTPStatus.CREATED)

        # ── Admin Create Home Page Ad ────────────────────────────────────────
        if path == "/api/ads":
            if not self._require_admin():
                return
            badge = str(data.get("badge", "PROMO")).strip() or "PROMO"
            title = str(data.get("title", "")).strip()
            subtitle = str(data.get("subtitle", "")).strip()
            cta_text = str(data.get("cta_text", "Book Now")).strip() or "Book Now"
            target_filter = str(data.get("target_filter", "all")).strip()
            bg_style = str(data.get("bg_style", "orange")).strip()
            if not title or not subtitle:
                return self.send_json({"error": "Ad title and subtitle are required."}, HTTPStatus.BAD_REQUEST)
            now = datetime.now().isoformat(timespec="seconds")
            with get_conn() as conn:
                cur = conn.execute(
                    "INSERT INTO ads (badge, title, subtitle, cta_text, target_filter, bg_style, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                    (badge, title, subtitle, cta_text, target_filter, bg_style, now),
                )
                ad = dict(conn.execute("SELECT * FROM ads WHERE id = ?", (cur.lastrowid,)).fetchone())
                return self.send_json({"ad": ad}, HTTPStatus.CREATED)

        # ── Admin Create Voucher ─────────────────────────────────────────────
        if path == "/api/admin/vouchers":
            if not self._require_admin():
                return
            code = str(data.get("code", "")).strip().upper()
            d_type = str(data.get("discount_type", "flat")).strip()
            d_val = max(0, int(data.get("discount_value") or 0))
            max_d = max(0, int(data.get("max_discount") or 0))
            desc = str(data.get("description", "")).strip()
            if not code or d_val <= 0:
                return self.send_json({"error": "Voucher code and discount value required."}, HTTPStatus.BAD_REQUEST)
            now = datetime.now().isoformat(timespec="seconds")
            with get_conn() as conn:
                try:
                    cur = conn.execute(
                        "INSERT INTO vouchers (code, discount_type, discount_value, max_discount, description, is_active, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
                        (code, d_type if d_type in ("flat", "percent") else "flat", d_val, max_d, desc, now),
                    )
                except sqlite3.IntegrityError:
                    return self.send_json({"error": "Voucher code already exists."}, HTTPStatus.CONFLICT)
                v = dict(conn.execute("SELECT * FROM vouchers WHERE id = ?", (cur.lastrowid,)).fetchone())
                return self.send_json({"voucher": v}, HTTPStatus.CREATED)

        return self.send_json({"error": "Endpoint not found."}, HTTPStatus.NOT_FOUND)

    # ── PATCH ────────────────────────────────────────────────────────────────

    def do_PATCH(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            data = self.read_json_body()
        except Exception:
            return self.send_json({"error": "Invalid JSON body."}, HTTPStatus.BAD_REQUEST)
        if data is None:
            return self.send_json({"error": "Request body required."}, HTTPStatus.BAD_REQUEST)

        # ── Workshop Online/Offline + GPS ────────────────────────────────────
        if path == "/api/workshop/status":
            shop_id = self._require_workshop()
            if not shop_id:
                return
            with get_conn() as conn:
                shop = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id,)).fetchone()
                if not shop:
                    return self.send_json({"error": "Workshop not found."}, HTTPStatus.NOT_FOUND)
                is_online = 1 if data.get("is_online") else 0
                lat = float(data["lat"]) if data.get("lat") not in (None, "") else shop["lat"]
                lng = float(data["lng"]) if data.get("lng") not in (None, "") else shop["lng"]
                conn.execute("UPDATE partner_shops SET is_online = ?, is_available = ?, lat = ?, lng = ? WHERE id = ?", (is_online, is_online, lat, lng, shop_id))
                updated = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id,)).fetchone()
                return self.send_json({"shop": sanitize_shop(updated)})

        # ── Workshop Update / Release Final Bill & Photos ────────────────────
        match_ws_booking = re.match(r"^/api/workshop/bookings/([^/]+)$", path)
        if match_ws_booking:
            shop_id = self._require_workshop()
            if not shop_id:
                return
            code = urllib.parse.unquote(match_ws_booking.group(1)).upper()
            with get_conn() as conn:
                existing = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not existing:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)
                if existing["assigned_shop_id"] != shop_id:
                    return self.send_json({"error": "This booking is not assigned to your workshop."}, HTTPStatus.FORBIDDEN)

                if data.get("status") == "completed" and "verify_code" in data:
                    entered = str(data.get("verify_code", "")).strip()
                    if not entered or entered != existing["completion_code"]:
                        return self.send_json({"error": "4-digit completion OTP does not match customer's code."}, HTTPStatus.BAD_REQUEST)

                fields = {}
                if "parts_cost" in data:
                    fields["parts_cost"] = max(0, int(data["parts_cost"] or 0))
                if "labor_cost" in data:
                    fields["labor_cost"] = max(0, int(data["labor_cost"] or 0))
                if "quote_note" in data:
                    fields["quote_note"] = str(data["quote_note"]).strip()
                if "assigned_mechanic_name" in data:
                    fields["assigned_mechanic_name"] = str(data["assigned_mechanic_name"]).strip()
                if "status" in data and data["status"] in VALID_STATUSES:
                    fields["status"] = data["status"]

                # Release hold on bill when workshop confirms final bill
                if data.get("release_bill"):
                    fields["bill_released"] = 1
                    fields["quote_status"] = "pending"
                    if existing["payment_status"] != "paid_to_platform":
                        fields["payment_status"] = "ready_to_pay"
                        fields["status"] = "quote_pending"

                # Recompute voucher discount if voucher already applied
                if existing["voucher_code"] and ("parts_cost" in fields or "labor_cost" in fields):
                    v = conn.execute("SELECT * FROM vouchers WHERE UPPER(code) = ?", (existing["voucher_code"].upper(),)).fetchone()
                    if v:
                        p = fields.get("parts_cost", existing["parts_cost"])
                        l = fields.get("labor_cost", existing["labor_cost"])
                        sub = int(existing["visit_fee"]) + int(p) + int(l)
                        after_mem = max(0, sub - int(existing["membership_discount"] or 0))
                        fields["voucher_discount"] = compute_voucher_discount(v, after_mem)

                try:
                    if data.get("before_photo_data"):
                        p = save_photo_data_url(data["before_photo_data"], existing["booking_code"], tag="ws_before")
                        if p:
                            fields["before_photo_path"] = p
                    if data.get("after_photo_data"):
                        p = save_photo_data_url(data["after_photo_data"], existing["booking_code"], tag="ws_after")
                        if p:
                            fields["after_photo_path"] = p
                except ValueError as e:
                    return self.send_json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

                if not fields:
                    return self.send_json({"error": "No valid fields provided."}, HTTPStatus.BAD_REQUEST)

                fields["updated_at"] = datetime.now().isoformat(timespec="seconds")
                set_sql = ", ".join(f"{k} = ?" for k in fields.keys())
                conn.execute(f"UPDATE bookings SET {set_sql} WHERE id = ?", list(fields.values()) + [existing["id"]])
                return self.send_json({"booking": fetch_booking_full(conn, "id = ?", (existing["id"],))})

        # ── Admin Routes ─────────────────────────────────────────────────────
        if not self._require_admin():
            return

        # Update registered user's role (customer -> workshop / admin)
        match_user_role = re.match(r"^/api/admin/users/(\d+)/role$", path)
        if match_user_role:
            uid = int(match_user_role.group(1))
            new_role = str(data.get("role", "")).strip().lower()
            zone = str(data.get("zone", "bashundhara")).strip().lower()
            if new_role not in VALID_ROLES:
                return self.send_json({"error": "Invalid role."}, HTTPStatus.BAD_REQUEST)
            with get_conn() as conn:
                u = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
                if not u:
                    return self.send_json({"error": "User not found."}, HTTPStatus.NOT_FOUND)
                shop_id_val = u["shop_id"]
                if new_role == "workshop" and not shop_id_val:
                    z_lat, z_lng = ZONE_COORDS.get(zone if zone in VALID_ZONES else "bashundhara")
                    now = datetime.now().isoformat(timespec="seconds")
                    cur = conn.execute(
                        """
                        INSERT INTO partner_shops
                        (shop_name, owner_name, phone, zone, address, supports_car, supports_bike, is_available,
                         payout_account, username, password, lat, lng, is_online, created_at)
                        VALUES (?, ?, ?, ?, ?, 1, 1, 1, 'bKash / Bank', ?, ?, ?, ?, 0, ?)
                        """,
                        (
                            f"{u['name']} Workshop",
                            u["name"],
                            u["phone"],
                            zone if zone in VALID_ZONES else "bashundhara",
                            "Dhaka Partner Location",
                            u["username"],
                            u["password"],
                            z_lat,
                            z_lng,
                            now,
                        ),
                    )
                    shop_id_val = cur.lastrowid
                conn.execute("UPDATE users SET role = ?, shop_id = ? WHERE id = ?", (new_role, shop_id_val, uid))
                # Update any live session for that user
                for sess in SESSIONS.values():
                    if sess.get("user_id") == uid:
                        sess["role"] = new_role
                        sess["shop_id"] = shop_id_val
                return self.send_json({"user": sanitize_user(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())})

        match_booking = re.match(r"^/api/bookings/([^/]+)$", path)
        if match_booking:
            code = urllib.parse.unquote(match_booking.group(1)).upper()
            with get_conn() as conn:
                existing = conn.execute("SELECT * FROM bookings WHERE UPPER(booking_code) = ?", (code,)).fetchone()
                if not existing:
                    return self.send_json({"error": "Booking not found."}, HTTPStatus.NOT_FOUND)

                if data.get("status") == "completed" and "verify_code" in data:
                    entered = str(data.get("verify_code", "")).strip()
                    if entered and entered != existing["completion_code"]:
                        return self.send_json({"error": "4-digit completion code does not match customer's code."}, HTTPStatus.BAD_REQUEST)

                fields = {}
                if "status" in data and data["status"] in VALID_STATUSES:
                    fields["status"] = data["status"]
                if "assigned_shop_id" in data:
                    fields["assigned_shop_id"] = int(data["assigned_shop_id"]) if data["assigned_shop_id"] else None
                if "assigned_mechanic_name" in data:
                    fields["assigned_mechanic_name"] = str(data["assigned_mechanic_name"]).strip()
                if "parts_cost" in data:
                    fields["parts_cost"] = max(0, int(data["parts_cost"] or 0))
                if "labor_cost" in data:
                    fields["labor_cost"] = max(0, int(data["labor_cost"] or 0))
                if "platform_commission" in data:
                    fields["platform_commission"] = max(0, int(data["platform_commission"] or 0))
                if "quote_note" in data:
                    fields["quote_note"] = str(data["quote_note"]).strip()
                if "quote_status" in data and data["quote_status"] in ("none", "pending", "approved", "rejected"):
                    fields["quote_status"] = data["quote_status"]
                if "bill_released" in data:
                    fields["bill_released"] = 1 if data["bill_released"] else 0
                if "escalated_to_shop" in data:
                    fields["escalated_to_shop"] = 1 if data["escalated_to_shop"] else 0
                if "payment_method" in data and data["payment_method"] in ("bKash", "Nagad", "Cash"):
                    fields["payment_method"] = data["payment_method"]
                if "payment_status" in data and data["payment_status"] in ("on_hold", "ready_to_pay", "unpaid", "paid_to_platform"):
                    fields["payment_status"] = data["payment_status"]
                if "shop_payout_status" in data and data["shop_payout_status"] in ("pending", "settled"):
                    fields["shop_payout_status"] = data["shop_payout_status"]

                if not fields:
                    return self.send_json({"error": "No valid fields to update."}, HTTPStatus.BAD_REQUEST)

                fields["updated_at"] = datetime.now().isoformat(timespec="seconds")
                set_sql = ", ".join(f"{k} = ?" for k in fields.keys())
                conn.execute(f"UPDATE bookings SET {set_sql} WHERE id = ?", list(fields.values()) + [existing["id"]])
                return self.send_json({"booking": fetch_booking_full(conn, "id = ?", (existing["id"],))})

        match_shop = re.match(r"^/api/shops/(\d+)$", path)
        if match_shop:
            shop_id_p = int(match_shop.group(1))
            with get_conn() as conn:
                existing = conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id_p,)).fetchone()
                if not existing:
                    return self.send_json({"error": "Shop not found."}, HTTPStatus.NOT_FOUND)
                if "is_available" in data:
                    conn.execute("UPDATE partner_shops SET is_available = ? WHERE id = ?", (1 if data["is_available"] else 0, shop_id_p))
                shop = sanitize_shop(conn.execute("SELECT * FROM partner_shops WHERE id = ?", (shop_id_p,)).fetchone(), include_secret=True)
                return self.send_json({"shop": shop})

        match_ad = re.match(r"^/api/ads/(\d+)$", path)
        if match_ad:
            ad_id = int(match_ad.group(1))
            with get_conn() as conn:
                existing = conn.execute("SELECT * FROM ads WHERE id = ?", (ad_id,)).fetchone()
                if not existing:
                    return self.send_json({"error": "Ad not found."}, HTTPStatus.NOT_FOUND)
                if "is_active" in data:
                    conn.execute("UPDATE ads SET is_active = ? WHERE id = ?", (1 if data["is_active"] else 0, ad_id))
                ad = dict(conn.execute("SELECT * FROM ads WHERE id = ?", (ad_id,)).fetchone())
                return self.send_json({"ad": ad})

        return self.send_json({"error": "Endpoint not found."}, HTTPStatus.NOT_FOUND)

    def do_DELETE(self):
        if not self._require_admin():
            return
        parsed = urllib.parse.urlparse(self.path)
        match_ad = re.match(r"^/api/ads/(\d+)$", parsed.path)
        if match_ad:
            ad_id = int(match_ad.group(1))
            with get_conn() as conn:
                conn.execute("DELETE FROM ads WHERE id = ?", (ad_id,))
            return self.send_json({"deleted": True})
        match_voucher = re.match(r"^/api/admin/vouchers/(\d+)$", parsed.path)
        if match_voucher:
            vid = int(match_voucher.group(1))
            with get_conn() as conn:
                conn.execute("DELETE FROM vouchers WHERE id = ?", (vid,))
            return self.send_json({"deleted": True})
        return self.send_json({"error": "Endpoint not found."}, HTTPStatus.NOT_FOUND)


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    init_db()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer((host, port), AppHandler)
    print(f"Mech server listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")


if __name__ == "__main__":
    main()
